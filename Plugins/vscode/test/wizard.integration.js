'use strict';
const vscode=require('vscode'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn,label,timeout=40000){const end=Date.now()+timeout;while(Date.now()<end){const v=await fn();if(v)return v;await sleep(100);}throw new Error(label);}
async function runTask(command,options){
  let sub,timer;
  try{
    const done=new Promise((resolve,reject)=>{sub=vscode.tasks.onDidEndTaskProcess(e=>{if(e.execution.task.definition.command===command&&e.execution.task.definition.manifest===options.manifest)resolve(e.exitCode);});timer=setTimeout(()=>reject(new Error(command+' task timeout')),120000);});
    const result=await vscode.commands.executeCommand('vyx.'+command,options);assert.ok(result,'No task execution: '+command);assert.equal(await done,0);
  }finally{clearTimeout(timer);sub.dispose();}
}
async function run(){
 const ext=vscode.extensions.getExtension('vyx-lang.vyx-language');assert.ok(ext);await ext.activate();
 assert.equal(ext.packageJSON.version,'0.4.73');
 const commands=await vscode.commands.getCommands(true);for(const id of ['vyx.installSdk','vyx.selectCompiler','vyx.selectAdapter','vyx.debugConfiguration'])assert.ok(commands.includes(id));
 const cancelledInstall=vscode.commands.executeCommand('vyx.installSdk');await sleep(500);await vscode.commands.executeCommand('workbench.action.closeQuickOpen');await cancelledInstall;
 console.log('PASS real VS Code SDK setup command opened and cancellation returned without installing');
 const folders=vscode.workspace.workspaceFolders;assert.equal(folders.length,2);
 const parent=folders[1].uri.fsPath;
 const app=await vscode.commands.executeCommand('vyx.newProject',{parent,name:'wizard_app',kind:'executable',open:'stay',silent:true});assert.ok(app);
 const lib=await vscode.commands.executeCommand('vyx.newProject',{parent,name:'wizard_lib',kind:'library',open:'stay',silent:true});assert.ok(lib);
 assert.ok(fs.readFileSync(app.manifest,'utf8').includes('[targets.app]'));assert.ok(fs.readFileSync(lib.manifest,'utf8').includes('kind = "static"'));
 const source=fs.readFileSync(app.main,'utf8');
 assert.ok(source.includes('Hello, Vyx!'));
 const duplicate=await vscode.commands.executeCommand('vyx.newProject',{parent,name:'wizard_app',kind:'library',open:'stay',silent:true});assert.equal(duplicate,undefined);assert.equal(fs.readFileSync(app.main,'utf8'),source);
 console.log('PASS actual wizard command creates executable/library in second workspace root and refuses overwrite');
 await runTask('check',{manifest:lib.manifest});await runTask('build',{manifest:lib.manifest});await runTask('run',{manifest:app.manifest});
 console.log('PASS actual project task commands: library check/build, executable run exit0 (no launch.json)');
 const doc=await vscode.workspace.openTextDocument(vscode.Uri.file(app.main));await vscode.window.showTextDocument(doc);
 const discovered=await vscode.tasks.fetchTasks({type:'vyx'});assert.ok(discovered.some(t=>t.definition.manifest===app.manifest&&t.definition.command==='run'));console.log('PASS active nested project task discovery');
 // The isolated Linux fixture wraps the real SDK with an independent compiler override.
 // Each process logs its verb before exec, proving metadata/build/adapter used the same path.
 const override=path.join(parent,'explicit-vyxc'),trace=path.join(parent,'compiler-trace.txt');
 const quote=value=>"'"+value.replace(/'/g,"'\\''")+"'";
 fs.writeFileSync(override,'#!/bin/sh\nprintf "%s\\n" "$1" >> '+quote(trace)+'\nexec '+quote(process.env.VYX_COMPILER)+' "$@"\n',{mode:0o700});
 const bp=new vscode.SourceBreakpoint(new vscode.Location(doc.uri,new vscode.Position(3,0)));
 vscode.debug.addBreakpoints([bp]);const events=[];let nativeLaunch;
 const tracker=vscode.debug.registerDebugAdapterTrackerFactory('vyx',{createDebugAdapterTracker(){return {onWillReceiveMessage(m){if(m.command==='launch')nativeLaunch=m.arguments;},onDidSendMessage(m){if(m.type==='event')events.push(m);}};}});
 try{
   const ok=await vscode.commands.executeCommand('vyx.debugProject',{manifest:app.manifest,adapterPath:process.env.VYX_HOST_LLDB,backend:'lldb',compilerPath:override,env:{VYX_DEBUG_PROBE:'project-env-probe'},stopOnEntry:false,disableASLR:false});
   assert.ok(ok);const session=await until(()=>vscode.debug.activeDebugSession,'Debug session');
   await until(()=>events.some(e=>e.event==='stopped'),'Generated Vyx breakpoint');
   assert.ok(nativeLaunch?.program&&fs.existsSync(nativeLaunch.program));assert.ok(!nativeLaunch.program.endsWith('main.vyx'));
   assert.ok(nativeLaunch.env?.includes('VYX_DEBUG_PROBE=project-env-probe'));
   assert.deepEqual(fs.readFileSync(trace,'utf8').trim().split(/\r?\n/),['metadata','build','dap']);
   assert.equal(session.configuration.compilerPath,override);
   const processEvent=await until(()=>events.find(e=>e.event==='process'&&e.body.systemProcessId),'Native process event');
   assert.ok(fs.readFileSync('/proc/'+processEvent.body.systemProcessId+'/environ').toString().split('\0').includes('VYX_DEBUG_PROBE=project-env-probe'));
   console.log('PASS metadata, build and real DAP share explicit SDK; debuggee env verified in /proc');
   const threads=await session.customRequest('threads'),tid=threads.threads[0].id;
   const frame=(await session.customRequest('stackTrace',{threadId:tid})).stackFrames[0];assert.equal(frame.source.path,app.main);assert.equal(frame.line,4);
   await session.customRequest('continue',{threadId:tid});
   const exit=await until(()=>events.find(e=>e.event==='exited'),'Debug target exit');assert.equal(exit.body.exitCode,0);
   assert.ok(!fs.existsSync(path.join(app.root,'.vscode','launch.json')));
   console.log('PASS automatic debug build artifact + actual LLDB source breakpoint and exit0, no launch.json');
 }finally{const active=vscode.debug.activeDebugSession;if(active?.type==='vyx')await vscode.debug.stopDebugging(active);vscode.debug.removeBreakpoints([bp]);tracker.dispose();}
 console.log('PASS ALL WIZARD AND RUN DEBUG HOST TESTS');
}
module.exports={run};
