'use strict';
const vscode = require('vscode');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function until(fn, label, timeout=25000) {
  const end=Date.now()+timeout; let last;
  while(Date.now()<end) { try { last=await fn();if(last)return last; } catch(e){last=e;} await sleep(200); }
  throw new Error(label+': '+String(last));
}
function positions(doc, word) { return doc.positionAt(doc.getText().indexOf(word)); }
async function realDebug(folder) {
  const core=require('../core'),cp=require('node:child_process');
  const source=vscode.Uri.joinPath(folder.uri,'debug-host-probe.vyx'), program=path.join(folder.uri.fsPath,'debug-host-probe');
  fs.writeFileSync(source.fsPath,'fn main()->i32 {\n    var n=40;\n    n+=2;\n    return n;\n}\n');
  const build=cp.spawnSync(core.resolveCompiler(process.env.VYX_COMPILER),[source.fsPath,'-g','--emit=exe','-o',program],{cwd:folder.uri.fsPath,encoding:'utf8',timeout:90000});
  assert.equal(build.status,0,build.stderr);
  const events=[];
  const tracking=vscode.debug.registerDebugAdapterTrackerFactory('vyx',{createDebugAdapterTracker(){return {
    onWillReceiveMessage(m){console.log('DAP =>',m.command||m.event||m.type, m.command==='launch'?JSON.stringify(m.arguments):'');},
    onDidSendMessage(m){console.log('DAP <=',m.command||m.event||m.type,m.success===false?m.message||'failure':'');if(m.type==='event')events.push(m);},
    onError(e){console.log('DAP ERROR',String(e));},onExit(code,signal){console.log('DAP EXIT',code,signal);}
  };}});
  const bp=new vscode.SourceBreakpoint(new vscode.Location(source,new vscode.Position(2,0)));
  vscode.debug.addBreakpoints([bp]);
  try {
    const adapterPath=process.env.VYX_HOST_LLDB;
    const started=await vscode.debug.startDebugging(folder,{type:'vyx',request:'launch',name:'Vyx actual native host probe',program,cwd:folder.uri.fsPath,args:[],backend:adapterPath?'lldb':'gdb',adapterPath,stopOnEntry:true,disableASLR:false});
    assert.ok(started,'Debug session start returned false');
    const session=await until(()=>vscode.debug.activeDebugSession,'Debug active session');
    assert.equal(session.type,'vyx');
    await until(()=>events.some(x=>x.event==='stopped'),'Actual native debugger stop');
    const threads=await session.customRequest('threads');assert.ok(threads.threads.length>0);
    const tid=threads.threads[0].id;
    let frame=(await session.customRequest('stackTrace',{threadId:tid})).stackFrames[0];
    // LLDB can stop at executable _start before reaching source-level main.
    if(frame.source?.path!==source.fsPath||frame.line!==3){
      const stops=events.filter(x=>x.event==='stopped').length;
      await session.customRequest('continue',{threadId:tid});
      await until(()=>events.filter(x=>x.event==='stopped').length>stops,'Source breakpoint stop');
      frame=(await session.customRequest('stackTrace',{threadId:tid})).stackFrames[0];
    }
    assert.equal(frame.source?.path,source.fsPath);
    assert.equal(frame.line,3);
    const value=await session.customRequest('evaluate',{expression:'n',frameId:frame.id,context:'watch'});
    assert.ok(value.result.includes('40'),JSON.stringify(value));
    await session.customRequest('continue',{threadId:tid});
    const exited=await until(()=>events.find(x=>x.event==='exited'),'Native process exited');assert.equal(exited.body.exitCode,42);
    console.log('PASS real VS Code native DAP descriptor, source breakpoint, native thread/stack/evaluate, exit 42');
  } finally {
    const active=vscode.debug.activeDebugSession;if(active?.type==='vyx')await vscode.debug.stopDebugging(active);
    vscode.debug.removeBreakpoints([bp]);tracking.dispose();
  }
}
async function run(){
  const extension=vscode.extensions.getExtension('vyx-lang.vyx-language');assert.ok(extension);
  await extension.activate();assert.ok(extension.isActive);
  const folder=vscode.workspace.workspaceFolders?.[0];assert.ok(folder);
  const main=vscode.Uri.joinPath(folder.uri,'src','main.vyx');
  const doc=await vscode.workspace.openTextDocument(main);assert.equal(doc.languageId,'vyx');
  const editor=await vscode.window.showTextDocument(doc);
  console.log('PASS real extension activation / language registration');
  const position=positions(doc,'sum_to');
  const defs=await until(async()=>{const result=await vscode.commands.executeCommand('vscode.executeDefinitionProvider',main,position);return result?.length?result:null;},'Native definition');
  assert.ok(defs.some(x=>(x.targetUri||x.uri).fsPath.endsWith('math.vyx')));
  const hovers=await vscode.commands.executeCommand('vscode.executeHoverProvider',main,position);
  assert.ok(hovers?.length);console.log('PASS real editor definition and hover from native language client');
  const comp=await vscode.commands.executeCommand('vscode.executeCompletionItemProvider',main,position);
  assert.ok(comp?.items?.length);
  const refs=await vscode.commands.executeCommand('vscode.executeReferenceProvider',main,position);
  assert.ok(refs?.length>=2);
  const local=positions(doc,'total');
  const rename=await vscode.commands.executeCommand('vscode.executeDocumentRenameProvider',main,local,'sum_result');
  assert.ok(rename?.size>0);
  console.log('PASS real editor completion, references and rename edit');
  const original=doc.getText();
  const invalid=original.replace('return 0;','return true;');
  const all=new vscode.Range(doc.positionAt(0),doc.positionAt(doc.getText().length));
  assert.ok(await editor.edit(b=>b.replace(all,invalid)));
  await until(()=>vscode.languages.getDiagnostics(main).find(x=>x.severity===vscode.DiagnosticSeverity.Error),'Native diagnostic');
  assert.ok(await editor.edit(b=>b.replace(new vscode.Range(doc.positionAt(0),doc.positionAt(doc.getText().length)),original.replace('let total =','let total='))));
  await until(()=>vscode.languages.getDiagnostics(main).length===0,'Diagnostic cleared');
  const formatting=await vscode.commands.executeCommand('vscode.executeFormatDocumentProvider',main,{tabSize:4,insertSpaces:true});
  assert.ok(formatting?.length>0);
  assert.equal(fs.readFileSync(main.fsPath,'utf8'),original);
  console.log('PASS true diagnostics open/edit/clear and formatting, no disk modification');
  const tasks=(await vscode.tasks.fetchTasks({type:'vyx'})).filter(t=>t.definition.type==='vyx');
  assert.ok(['build','check','run','test'].every(x=>tasks.some(t=>t.definition.command===x)));
  const check=tasks.find(t=>t.definition.command==='check');
  assert.ok(check.execution instanceof vscode.ProcessExecution);
  let taskExecution;
  const result=new Promise((resolve,reject)=>{
    const timeout=setTimeout(()=>{subscription.dispose();reject(new Error('Task timeout'));},120000);
    const subscription=vscode.tasks.onDidEndTaskProcess(e=>{
      if(e.execution.task.definition.type!=='vyx'||e.execution.task.definition.command!=='check')return;
      clearTimeout(timeout);subscription.dispose();resolve(e.exitCode);
    });
  });
  taskExecution=await vscode.tasks.executeTask(check);assert.ok(taskExecution);assert.equal(await result,0);
  console.log('PASS real VS Code task provider enumeration and execute check exit 0');
  // Reset unsaved content so test shutdown never asks to save.
  await editor.edit(b=>b.replace(new vscode.Range(doc.positionAt(0),doc.positionAt(doc.getText().length)),original));
  await vscode.commands.executeCommand('workbench.action.revertAndCloseActiveEditor');
  if(process.env.VYX_HOST_TEST_DAP==='1')await realDebug(folder);
  console.log('PASS ALL REAL EXTENSION HOST TESTS');
}
module.exports={run};
