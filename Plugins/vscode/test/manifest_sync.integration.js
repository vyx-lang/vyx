"use strict";
const vscode=require('vscode'),assert=require('node:assert/strict'),fs=require('node:fs');
const wait=ms=>new Promise(r=>setTimeout(r,ms));
function trace(){try{return fs.readFileSync(process.env.VYX_HOST_TRACE,'utf8').trim().split('\n').filter(Boolean).map(JSON.parse)}catch{return []}}
async function until(fn,msg,timeout=15000){const end=Date.now()+timeout;while(Date.now()<end){const v=fn();if(v)return v;await wait(100);}throw Error(msg);}
async function run(){
 const ext=vscode.extensions.getExtension('vyx-lang.vyx-language');assert.ok(ext);await ext.activate();
 const root=vscode.workspace.workspaceFolders[0].uri,uri=vscode.Uri.joinPath(root,'Vyx.toml'),other=vscode.Uri.joinPath(root,'unrelated.toml');
 const manifest=await vscode.workspace.openTextDocument(uri),ed=await vscode.window.showTextDocument(manifest);
 const opened=await until(()=>trace().find(x=>x.direction==='client'&&x.msg.method==='textDocument/didOpen'&&x.msg.params.textDocument.uri===uri.toString()),'manifest didOpen missing');
 assert.equal(opened.msg.params.textDocument.text,manifest.getText());
 assert.ok(await ed.edit(b=>b.insert(new vscode.Position(0,0),'# dirty comment\n')));assert.ok(manifest.isDirty);
 const change=await until(()=>trace().find(x=>x.direction==='client'&&x.msg.method==='textDocument/didChange'&&x.msg.params.textDocument.uri===uri.toString()&&x.msg.params.textDocument.version===manifest.version),'manifest versioned didChange missing');
 const d=await vscode.workspace.openTextDocument(other),o=await vscode.window.showTextDocument(d);assert.ok(await o.edit(b=>b.insert(new vscode.Position(0,0),'# ignored\n')));await wait(1000);
 assert.ok(!trace().some(x=>x.direction==='client'&&x.msg.params?.textDocument?.uri===other.toString()));
 console.log('PASS manifest exact sync with version '+change.msg.params.textDocument.version+' and unrelated TOML not sent');
 await vscode.commands.executeCommand('workbench.action.revertAndCloseActiveEditor');await vscode.window.showTextDocument(manifest);await vscode.commands.executeCommand('workbench.action.revertAndCloseActiveEditor');
}
module.exports={run};
