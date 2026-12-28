'use strict';
const vscode = require('vscode');
const { LanguageClient } = require('vscode-languageclient/node');
const path = require('node:path');
const fs = require('node:fs');
const os = require('node:os');
const execFile = require('node:util').promisify(require('node:child_process').execFile);
const core = require('./core');
const sdk=require('./sdk');
let extensionContext,setupPromise,missingPrompted=false;
let client, output, transition = Promise.resolve(), stopped = false;

function isManifestUri(uri) { return uri?.scheme==='file'&&path.basename(uri.fsPath)==='Vyx.toml'; }
function isVyxSource(doc) { return doc?.languageId==='vyx'&&!isManifestUri(doc.uri); }
function config(uri) { return vscode.workspace.getConfiguration('vyx', uri); }
function compiler(uri, override) {
  return core.resolveCompiler(override || config(uri).get('compilerPath'));
}
function folderFor(uri) { return uri && vscode.workspace.getWorkspaceFolder(uri); }
function activeUri() { return vscode.window.activeTextEditor?.document.uri; }
function message(error) { const text = error instanceof Error ? error.message : String(error); output.appendLine(text); vscode.window.showErrorMessage('Vyx: ' + text); }
async function start() {
  if (stopped || !vscode.workspace.isTrusted) return;
  try {
    const uri = vscode.workspace.workspaceFolders?.[0]?.uri || activeUri();
    let command;try{command=compiler(uri);}catch(e){output.appendLine(String(e));if(!missingPrompted){missingPrompted=true;void sdkSetup(uri,true);}return;}
    missingPrompted=false;
    const workers = config(uri).get('lspWorkers', 2);
    const launch=core.protocolLaunch(command);
    const server = { command:launch.command, args: ['lsp'], // Omit transport: executable client defaults to stdio without appending --stdio.

      options: { env:{ ...launch.env,VYX_LSP_WORKERS:String(workers) } } };
    client = new LanguageClient('vyx','Vyx Language Server',server,{
      // Exact manifest name: versioned buffer synchronization is required before any cross-document edit.
      documentSelector:[{scheme:'file',language:'vyx'},{scheme:'file',pattern:'**/Vyx.toml'}],
      middleware:{
        provideCompletionItem(doc,pos,ctx,token,next){ return isVyxSource(doc) ? next(doc,pos,ctx,token) : undefined; },
        provideHover(doc,pos,token,next){ return isVyxSource(doc) ? next(doc,pos,token) : undefined; },
        provideDefinition(doc,pos,token,next){ return isVyxSource(doc) ? next(doc,pos,token) : undefined; },
        provideReferences(doc,pos,ctx,token,next){ return isVyxSource(doc) ? next(doc,pos,ctx,token) : undefined; },
        prepareRename(doc,pos,token,next){ return isVyxSource(doc) ? next(doc,pos,token) : undefined; },
        provideRenameEdits(doc,pos,name,token,next){ return isVyxSource(doc) ? next(doc,pos,name,token) : undefined; },
        provideDocumentSymbols(doc,token,next){ return isVyxSource(doc) ? next(doc,token) : undefined; },
        provideDocumentFormattingEdits(doc,opts,token,next){ return isVyxSource(doc) ? next(doc,opts,token) : undefined; },
        provideSignatureHelp(doc,pos,ctx,token,next){ return isVyxSource(doc) ? next(doc,pos,ctx,token) : undefined; },
        provideDocumentSemanticTokens(doc,token,next){ return isVyxSource(doc) ? next(doc,token) : undefined; },
        provideDocumentRangeSemanticTokens(doc,range,token,next){ return isVyxSource(doc) ? next(doc,range,token) : undefined; },
        provideCodeActions(doc,range,ctx,token,next){ return isVyxSource(doc) ? next(doc,range,ctx,token) : undefined; },
        handleDiagnostics(uri,diagnostics,next){ if(!isManifestUri(uri)) next(uri,diagnostics); }
      },
      outputChannel:output,
      diagnosticCollectionName:'vyx'
    });
    await client.start();
    output.appendLine('Started Vyx language server: '+command);
  } catch (e) { const failed = client; client = undefined; if (failed) await failed.dispose().catch(()=>{}); message(e); }
}
function restart() {
  transition = transition.catch(message).then(async()=>{
    const previous=client; client=undefined;
    if(previous) await previous.dispose();
    await start();
  });
  return transition;
}
function taskFor(folder, definition) {
  const uri=folder.uri;
  const command=compiler(uri,definition.compilerPath);
  const manifest=core.manifestPath(definition.manifest || path.join(uri.fsPath,'Vyx.toml'),uri.fsPath);
  const args=core.taskArguments(definition,manifest,config(uri).get('jobs',2));
  const kind=definition.command;
  const visibleBuild=kind==='build'&&!Object.keys(process.env).some(key=>key.toUpperCase()==='VYX_BUILD_OUTPUT');
  const task=new vscode.Task({...definition,manifest,type:'vyx'},folder,'Vyx: '+kind+' ('+path.basename(path.dirname(manifest))+')','vyx',
    new vscode.ProcessExecution(command,args,{ cwd:path.dirname(manifest),...(visibleBuild?{env:{VYX_BUILD_OUTPUT:'summary'}}:{}) }),['$vyx']);
  if(kind==='build') task.group=vscode.TaskGroup.Build;
  if(kind==='test') task.group=vscode.TaskGroup.Test;
  return task;
}
async function projectContext(options={},fallbackFolder){
  const uri=options.uri || activeUri();
  let folder=options.manifest ? folderFor(vscode.Uri.file(options.manifest)) : folderFor(uri) || fallbackFolder;
  const folders=vscode.workspace.workspaceFolders || [];
  if(!folder && folders.length===1)folder=folders[0];
  if(!folder && folders.length>1)folder=await vscode.window.showWorkspaceFolderPick();
  if(!folder)throw new Error('Open a folder containing Vyx.toml, or create a Vyx project.');
  const manifest=options.manifest?core.manifestPath(options.manifest,folder.uri.fsPath):core.findManifest(uri && folderFor(uri)===folder?path.dirname(uri.fsPath):folder.uri.fsPath,folder.uri.fsPath);
  if(!manifest)throw new Error('No Vyx.toml found in the selected workspace.');
  return {folder,manifest};
}
async function selectRunnable(project,requested,compilerPath){
  const result=await execFile(compiler(project.folder.uri,compilerPath),['metadata','--manifest',project.manifest],{cwd:path.dirname(project.manifest),timeout:30000,maxBuffer:8*1024*1024,windowsHide:true});
  const choices=core.runnableTargets(JSON.parse(result.stdout));if(!choices.targets.length)throw new Error('This project has no executable target. Build its library instead.');
  if(requested){if(!choices.targets.includes(requested))throw new Error('Not an executable target: '+requested);return requested;}
  if(choices.default)return choices.default;
  if(choices.targets.length===1)return choices.targets[0];
  return vscode.window.showQuickPick(choices.targets,{placeHolder:'Select a Vyx executable target'});
}
async function projectCommand(kind,options={}){
  try {
    const p=await projectContext(options);
    const target=kind==='run'?await selectRunnable(p,options.target):options.target;
    if(kind==='run'&&!target)return;
    return await vscode.tasks.executeTask(taskFor(p.folder,{type:'vyx',command:kind,manifest:p.manifest,target}));
  } catch(e) { message(e);return undefined; }
}
async function newProjectWizard(input){
  try{
    const preset=input&&!input.scheme?input:{};
    let parent=preset.parent;
    if(!parent){
      const selected=await vscode.window.showOpenDialog({canSelectFolders:true,canSelectFiles:false,canSelectMany:false,defaultUri:input?.scheme==='file'?input:vscode.workspace.workspaceFolders?.[0]?.uri,openLabel:'Select parent folder for new Vyx project'});
      if(!selected?.length)return;parent=selected[0].fsPath;
    }
    let kind=preset.kind;
    if(!kind){const selected=await vscode.window.showQuickPick([{label:'Executable application',description:'A runnable native program',kind:'executable'},{label:'Static library',description:'An importable Vyx module',kind:'library'}],{placeHolder:'Select Vyx project template'});if(!selected)return;kind=selected.kind;}
    let name=preset.name;
    if(!name){name=await vscode.window.showInputBox({prompt:'Project name (new subfolder)',validateInput(value){try{core.validateProjectName(value);if(fs.existsSync(path.join(parent,value)))return 'A file or directory with that name already exists.';}catch(e){return e.message;}}});if(!name)return;}
    const created=core.createProject(parent,name,kind);
    const uri=vscode.Uri.file(created.root);
    let action=preset.open;
    if(!action){action=await vscode.window.showQuickPick(['Open project in new window','Add to current workspace','Keep current workspace'],{placeHolder:'Project created. How would you like to open it?'});}
    if(action==='Open project in new window'||action==='new')await vscode.commands.executeCommand('vscode.openFolder',uri,true);
    else if(action==='Add to current workspace'||action==='add'){
      if(!vscode.workspace.workspaceFolders?.some(f=>f.uri.fsPath===created.root)){
        if(!vscode.workspace.updateWorkspaceFolders(vscode.workspace.workspaceFolders?.length||0,0,{uri,name:created.root.split(path.sep).pop()}))throw new Error('Project created, but could not add workspace folder: '+created.root);
      }
      if(!preset.silent)await vscode.window.showTextDocument(await vscode.workspace.openTextDocument(vscode.Uri.file(created.main)));
    }
    if(!preset.silent)vscode.window.showInformationMessage('Created Vyx '+kind+' project: '+created.root);
    return created;
  }catch(e){message(e);return undefined;}
}
async function buildDebugArtifact(p,target,compilerPath){
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'vyx-debug-artifact-')), artifact=path.join(dir,'artifact.txt');
  const task=taskFor(p.folder,{type:'vyx',command:'build',manifest:p.manifest,target,compilerPath,debug:true,args:['--artifact-file',artifact]});
  let subscription,timer,running,resolveEnd,rejectEnd;
  const finished=new Promise((resolve,reject)=>{resolveEnd=resolve;rejectEnd=reject;subscription=vscode.tasks.onDidEndTaskProcess(e=>{
    if(e.execution.task.definition.args?.includes(artifact))resolve(e.exitCode);
  });timer=setTimeout(()=>{running?.terminate();reject(new Error('Debug build timed out.'));},180000);});
  try{
    running=await vscode.tasks.executeTask(task);
    const status=await finished;
    if(status!==0)throw new Error('Debug build failed (exit '+status+'). See the Vyx task terminal.');
    const program=fs.readFileSync(artifact,'utf8').trim();
    if(!path.isAbsolute(program)||!fs.statSync(program).isFile())throw new Error('Compiler did not return a valid executable artifact.');
    return program;
  }finally{clearTimeout(timer);subscription.dispose();if(fs.existsSync(artifact))fs.unlinkSync(artifact);fs.rmdirSync(dir);}
}
async function debugProject(options={}){
 try{
  const p=await projectContext(options);
  return await vscode.debug.startDebugging(p.folder,{...options,type:'vyx',request:'launch',name:'Debug Vyx Project',project:true,manifest:p.manifest});
 }catch(e){message(e);return false;}
}
async function updateCompiler(uri,value){
 const cfg=config(uri),inspected=cfg.inspect('compilerPath');
 const target=inspected?.workspaceFolderValue!==undefined?vscode.ConfigurationTarget.WorkspaceFolder:inspected?.workspaceValue!==undefined?vscode.ConfigurationTarget.Workspace:vscode.ConfigurationTarget.Global;
 await cfg.update('compilerPath',value,target);
}
async function browseCompiler(uri){
 const result=await vscode.window.showOpenDialog({canSelectFiles:true,canSelectMany:false,defaultUri:uri,openLabel:'Select Vyx compiler'});
 if(result?.length){const value=core.resolveCompiler(result[0].fsPath);await updateCompiler(uri,value);return value;}
}
function sdkSetup(uri,missing=false){
 if(setupPromise)return setupPromise;
 setupPromise=(async()=>{
  const action=await vscode.window.showQuickPick(['Download official Latest','Choose release version','Browse local compiler','Cancel'],{placeHolder:missing?'Vyx compiler not found. Choose a setup option.':'Choose Vyx SDK installation option'});
  if(!action||action==='Cancel')return;
  if(action==='Browse local compiler')return browseCompiler(uri);
  const assetName=sdk.platformAsset();
  const latest=action==='Download official Latest';
  const list=await vscode.window.withProgress({location:vscode.ProgressLocation.Notification,title:'Reading official Vyx GitHub releases',cancellable:true},(_,token)=>{
   const controller=new AbortController(),subscription=token.onCancellationRequested(()=>controller.abort());
   return sdk.releases(latest,controller.signal).finally(()=>subscription.dispose());
  });
  const usable=list.filter(r=>!r.prerelease&&r.assets.some(a=>a.name===assetName)&&r.assets.some(a=>a.name===assetName+'.sha256'));
  if(!usable.length)throw Error('No published official SDK for this host in the requested releases.');
  const release=latest?usable[0]:(await vscode.window.showQuickPick(usable.map(r=>({label:r.name||r.tag_name,description:r.tag_name,release:r})),{placeHolder:'Choose a Vyx release'}))?.release;
  if(!release)return;
  const asset=sdk.releaseAsset(release,assetName);
  const confirmed=await vscode.window.showInformationMessage('Download '+asset.name+' ('+Math.ceil(asset.size/1024/1024)+' MiB) from the official Vyx GitHub release '+release.tag_name+' into extension-managed storage? SHA-256 will be verified. No PATH change.'+(release.sidecarOnly?' GitHub API limit: only the official published checksum sidecar is available, not the API digest.':''),{modal:true},'Download and verify');
  if(confirmed!=='Download and verify')return;
  const result=await vscode.window.withProgress({location:vscode.ProgressLocation.Notification,title:'Installing verified Vyx SDK',cancellable:true},(progress,token)=>{
   const controller=new AbortController(),subscription=token.onCancellationRequested(()=>controller.abort());let last=0;
   return sdk.install(release,path.join(extensionContext.globalStorageUri.fsPath,'sdk'),controller.signal,value=>{progress.report({increment:Math.max(0,value-last)});last=value;}).finally(()=>subscription.dispose());
  });
  const use=await vscode.window.showInformationMessage('Verified Vyx SDK installed. Select this compiler for Vyx tools and start its language server?', 'Use installed SDK','Browse other compiler');
  if(use==='Use installed SDK'){await updateCompiler(uri,result);return result;}
  if(use==='Browse other compiler')return browseCompiler(uri);
 })().catch(async e=>{output.appendLine(String(e));const action=await vscode.window.showErrorMessage('Vyx: '+e.message,'Browse local compiler','Official releases');if(action==='Browse local compiler')try{await browseCompiler(uri);}catch(e){message(e);}else if(action==='Official releases')await vscode.env.openExternal(vscode.Uri.parse('https://github.com/vyx-lang/vyx/releases'));}).finally(()=>{setupPromise=undefined;});
 return setupPromise;
}
async function chooseDebugConfiguration(){
 try{
  const kind=await vscode.window.showQuickPick(['Debug project (automatic build)','Debug existing executable','Open native launch.json editor'],{placeHolder:'Choose debug configuration type'});if(!kind)return;
  if(kind==='Open native launch.json editor')return vscode.commands.executeCommand('workbench.action.debug.configure');
  let p,cfg={type:'vyx',request:'launch',name:'Vyx Debug',project:kind.startsWith('Debug project')};
  if(cfg.project){
   const source=await vscode.window.showQuickPick(['Use active project','Browse Vyx.toml'],{placeHolder:'Choose project manifest'});if(!source)return;
   if(source==='Browse Vyx.toml'){
    const selected=await vscode.window.showOpenDialog({canSelectFiles:true,canSelectMany:false,filters:{'Vyx manifest':['toml']},openLabel:'Choose Vyx.toml'});if(!selected?.length)return;
    if(path.basename(selected[0].fsPath)!=='Vyx.toml')throw Error('Choose a Vyx.toml manifest.');
    p=await projectContext({manifest:selected[0].fsPath});
   }else p=await projectContext();
   cfg.manifest=p.manifest;
   const result=await execFile(compiler(p.folder.uri),['metadata','--manifest',p.manifest],{cwd:path.dirname(p.manifest),timeout:30000,maxBuffer:8*1024*1024,windowsHide:true});
   const choices=core.runnableTargets(JSON.parse(result.stdout));
   if(!choices.targets.length)throw Error('This project has no executable target.');
   cfg.target=(await vscode.window.showQuickPick(choices.targets.map(t=>({label:t,description:t===choices.default?'Default executable':''})),{placeHolder:'Choose executable target'}))?.label;if(!cfg.target)return;
  }else{
   const selected=await vscode.window.showOpenDialog({canSelectFiles:true,canSelectMany:false,openLabel:'Choose native Vyx executable'});if(!selected?.length)return;
   cfg.program=selected[0].fsPath;
  }
  const folder=p?.folder||folderFor(activeUri())||vscode.workspace.workspaceFolders?.[0];
  const cwdChoice=await vscode.window.showQuickPick(['Use project/executable directory','Choose working directory'],{placeHolder:'Working directory'});if(!cwdChoice)return;
  if(cwdChoice==='Choose working directory'){
   const selected=await vscode.window.showOpenDialog({canSelectFiles:false,canSelectFolders:true,canSelectMany:false,openLabel:'Choose working directory'});if(!selected?.length)return;cfg.cwd=selected[0].fsPath;
  }
  const args=await vscode.window.showInputBox({title:'Program arguments (JSON array)',value:'[]',validateInput(text){try{const x=JSON.parse(text);if(!Array.isArray(x)||x.some(v=>typeof v!=='string'))return 'Enter a JSON array of strings.';}catch{return 'Enter a valid JSON array.';}}});if(args===undefined)return;cfg.args=JSON.parse(args);
  const env=await vscode.window.showInputBox({title:'Debuggee environment (JSON object)',value:'{}',validateInput(text){try{const x=JSON.parse(text);if(!x||Array.isArray(x)||typeof x!=='object')return 'Enter a JSON object of environment names and string values.';core.debugEnvironment(x,'lldb');}catch(e){return e.message;}}});if(env===undefined)return;cfg.env=JSON.parse(env);
  const backend=await vscode.window.showQuickPick(['Use configured debugger','lldb','gdb'],{placeHolder:'Choose debugger backend'});if(!backend)return;if(backend!=='Use configured debugger')cfg.backend=backend;
  return vscode.debug.startDebugging(folder,cfg);
 }catch(e){message(e);}
}
function activate(context) {
  extensionContext=context;stopped=false; output=vscode.window.createOutputChannel('Vyx');
  context.subscriptions.push(output);
  context.subscriptions.push(vscode.window.registerTreeDataProvider('vyx.projectActions',{getTreeItem:item=>item,getChildren:()=>[]}));
  context.subscriptions.push(vscode.commands.registerCommand('vyx.newProject',newProjectWizard));
  context.subscriptions.push(vscode.commands.registerCommand('vyx.debugProject',debugProject));
  context.subscriptions.push(vscode.tasks.registerTaskProvider('vyx',{
    provideTasks(){
      const tasks=[];
      const projects=new Map();
      for(const folder of vscode.workspace.workspaceFolders||[]){
        const manifest=path.join(folder.uri.fsPath,'Vyx.toml');
        if(fs.existsSync(manifest))projects.set(manifest,folder);
      }
      const uri=activeUri(),folder=folderFor(uri);
      if(folder&&uri?.scheme==='file'){
        const manifest=core.findManifest(path.dirname(uri.fsPath),folder.uri.fsPath);
        if(manifest)projects.set(manifest,folder);
      }
      for(const [manifest,folder] of projects){
        try { for(const command of ['build','check','test','run']) tasks.push(taskFor(folder,{type:'vyx',command,manifest})); } catch(e) { output.appendLine(String(e)); }
      }return tasks;
    },
    resolveTask(task){ const folder=task.scope; if(!folder || typeof folder==='number') return; try{return taskFor(folder,task.definition);}catch(e){message(e);} }
  }));
  context.subscriptions.push(vscode.debug.registerDebugConfigurationProvider('vyx',{
    provideDebugConfigurations(){return [{type:'vyx',request:'launch',name:'Debug Vyx Project',project:true,stopOnEntry:false}];},
    resolveDebugConfiguration(folder, cfg){
      if(!cfg.type){ cfg.type='vyx';cfg.request='launch';cfg.name='Debug Vyx Project';cfg.project=true; }
      return cfg;
    },
    async resolveDebugConfigurationWithSubstitutedVariables(folder,cfg){
      try {
        if(cfg.request==='launch'){
          const backend=cfg.backend || config(folder?.uri).get('debugger.backend','lldb');
          if(cfg.env!==undefined)cfg.env=core.debugEnvironment(cfg.env,backend);
          if(!cfg.program&&cfg.project!==false){
            const p=await projectContext(cfg,folder);
            // Pin a single resolved compiler for metadata, build and the descriptor.
            cfg.compilerPath=compiler(p.folder.uri,cfg.compilerPath);
            const target=await selectRunnable(p,cfg.target,cfg.compilerPath);if(!target)return;
            cfg.program=await buildDebugArtifact(p,target,cfg.compilerPath);cfg.cwd=cfg.cwd||path.dirname(p.manifest);
          }
          if(!cfg.program){ const selected=await vscode.window.showOpenDialog({canSelectFiles:true,canSelectMany:false,defaultUri:folder?.uri,openLabel:'Select Vyx executable'}); if(!selected?.length)return;cfg.program=selected[0].fsPath; }
          if(!path.isAbsolute(cfg.program)) { if(!folder) throw new Error('Use an absolute executable path.'); cfg.program=path.resolve(folder.uri.fsPath,cfg.program); }
          if(!fs.statSync(cfg.program).isFile()) throw new Error('Program is not an executable file.');
          cfg.cwd=cfg.cwd || path.dirname(cfg.program);
          cfg.args=cfg.args || [];
          if(backend==='gdb' && cfg.stopAtBeginningOfMainSubprogram===undefined)cfg.stopAtBeginningOfMainSubprogram=Boolean(cfg.stopOnEntry);
        } else if(cfg.request==='attach'){
          cfg.pid=Number(cfg.pid); if(!Number.isInteger(cfg.pid)||cfg.pid<=0)throw new Error('Attach requires a positive PID.');
        }
        return cfg;
      }catch(e){message(e);return undefined;}
    }
  }));
  context.subscriptions.push(vscode.debug.registerDebugAdapterDescriptorFactory('vyx',{
    createDebugAdapterDescriptor(session){
      try{
        const cfg=session.configuration, uri=session.workspaceFolder?.uri;
        const cmd=compiler(uri,cfg.compilerPath);
        const args=core.debugArguments(cfg.backend || config(uri).get('debugger.backend','lldb'),cfg.adapterPath || config(uri).get('debugger.adapterPath',''));
        const launch=core.protocolLaunch(cmd);
        return new vscode.DebugAdapterExecutable(launch.command,args,{cwd:session.workspaceFolder?.uri.fsPath,env:launch.env});
      }catch(e){message(e);throw e;}
    }
  }));
  for(const kind of ['build','check','test','run'])context.subscriptions.push(vscode.commands.registerCommand('vyx.'+kind,options=>projectCommand(kind,options)));
  context.subscriptions.push(vscode.commands.registerCommand('vyx.restartServer',restart));
  context.subscriptions.push(vscode.commands.registerCommand('vyx.selectCompiler',async()=>{try{return await browseCompiler(activeUri()||vscode.workspace.workspaceFolders?.[0]?.uri);}catch(e){message(e);}}));
  context.subscriptions.push(vscode.commands.registerCommand('vyx.installSdk',()=>sdkSetup(activeUri()||vscode.workspace.workspaceFolders?.[0]?.uri)));
  context.subscriptions.push(vscode.commands.registerCommand('vyx.selectAdapter',async()=>{
    const uri=activeUri()||vscode.workspace.workspaceFolders?.[0]?.uri,result=await vscode.window.showOpenDialog({canSelectFiles:true,canSelectMany:false,defaultUri:uri,openLabel:'Select lldb-dap or gdb executable'});
    if(result?.length)await config(uri).update('debugger.adapterPath',result[0].fsPath,vscode.ConfigurationTarget.Global);
  }));
  context.subscriptions.push(vscode.commands.registerCommand('vyx.debugConfiguration',chooseDebugConfiguration));
  context.subscriptions.push(vscode.workspace.onDidChangeConfiguration(e=>{if(e.affectsConfiguration('vyx.compilerPath')||e.affectsConfiguration('vyx.lspWorkers'))void restart();}));
  context.subscriptions.push(vscode.workspace.onDidChangeWorkspaceFolders(()=>void restart()));
  void restart();
}
async function deactivate(){ stopped=true; await transition.catch(()=>{});const previous=client;client=undefined;if(previous)await previous.dispose(); }
module.exports={activate,deactivate};
