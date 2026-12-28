"use strict";
const vscode=require('vscode'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
async function runTask(command,manifest){let sub,timer;try{const done=new Promise((resolve,reject)=>{sub=vscode.tasks.onDidEndTaskProcess(e=>{if(e.execution.task.definition.command===command&&e.execution.task.definition.manifest===manifest)resolve(e.exitCode);});timer=setTimeout(()=>reject(Error('Task timeout '+command)),30000);});const task=await vscode.commands.executeCommand('vyx.'+command,{manifest,target:'app'});assert.ok(task);assert.equal(await done,0);}finally{clearTimeout(timer);sub?.dispose();}}
async function run(){
 const ext=vscode.extensions.getExtension('vyx-lang.vyx-language');assert.ok(ext);await ext.activate();const folder=vscode.workspace.workspaceFolders[0],manifest=path.join(folder.uri.fsPath,'Vyx.toml');
 for(const verb of ['build','run']){
  await runTask(verb,manifest);const root=process.env.VYX_PROGRESS_CAPTURE,stdout=fs.readFileSync(path.join(root,verb+'.stdout'),'utf8'),stderr=fs.readFileSync(path.join(root,verb+'.stderr'),'utf8');
  const rows=[...stderr.matchAll(/^\[(\d+)\/(\d+)\] (.+)$/gm)];assert.ok(rows.length>0,stderr);let last=0,total=Number(rows[0][2]);for(const m of rows){assert.equal(Number(m[2]),total);assert.ok(Number(m[1])>last);last=Number(m[1]);}assert.equal(last,total);
  assert.match(stderr,/^Target app\r?\noutput: .+\r?\nDuration: \d+\.\d{3} ms\r?\nTotal: \d+\.\d{3} ms$/m);
  if(verb==='run'){assert.match(stderr,/Cache .+ to .+ \[\d+\.\d{3} ms\]/);assert.match(stdout,/VYX_PROGRESS_PROBE/);}else{assert.match(stderr,/Compile|Compiling|Link/);if(!process.env.VYX_BUILD_OUTPUT)assert.equal(stdout.trim(),'');}
  console.log('VYX_PROGRESS_TASK PASS '+verb+' task exit0, stdout/stderr teed unmodified to real VSCode task terminal\n'+stderr+'\n'+stdout);
 }
 console.log('VYX_REAL_PROGRESS PASS actual VSCode build/run tasks');
}
module.exports={run};
