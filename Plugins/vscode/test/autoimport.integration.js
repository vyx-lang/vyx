"use strict";
const vscode=require('vscode'),assert=require('node:assert/strict'),fs=require('node:fs');
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function until(fn,label,timeout=30000){const end=Date.now()+timeout;while(Date.now()<end){try{const v=await fn();if(v)return v;}catch{}await wait(150);}throw Error(label);}
const trace=()=>{try{return fs.readFileSync(process.env.VYX_HOST_TRACE,'utf8').trim().split('\n').filter(Boolean).map(JSON.parse)}catch{return []}};
const name=i=>typeof i.label==='string'?i.label:i.label.label;
async function run(){
 const ext=vscode.extensions.getExtension('vyx-lang.vyx-language');assert.ok(ext);await ext.activate();
 const root=vscode.workspace.workspaceFolders[0].uri,uri=vscode.Uri.joinPath(root,'main.vyx'),manifest=vscode.Uri.joinPath(root,'Vyx.toml');
 const toml=await vscode.workspace.openTextDocument(manifest);const mt=await vscode.window.showTextDocument(toml);
 assert.ok(await mt.edit(b=>b.insert(new vscode.Position(0,0),'# Unsaved comment preserved\n')));assert.ok(toml.isDirty);
 const src=await vscode.workspace.openTextDocument(uri),ed=await vscode.window.showTextDocument(src);await wait(1000);
 const pos=new vscode.Position(1,0);ed.selection=new vscode.Selection(pos,pos);
 await vscode.commands.executeCommand('type',{text:'use std.math;'});
 await until(()=>toml.getText().includes('std:math'),'manual use did not automatically add std:math dependency');
 if(process.env.VYX_HOST_TRACE){const ed=await until(()=>trace().find(x=>x.direction==='server'&&x.msg.method==='workspace/applyEdit'&&x.msg.params.edit.documentChanges?.some(d=>d.textDocument?.uri===manifest.toString()&&Number.isInteger(d.textDocument.version))),'manifest versioned workspace/applyEdit missing');assert.ok(ed);}
 assert.ok(toml.getText().startsWith('# Unsaved comment preserved\n'));assert.ok(toml.isDirty);
 assert.match(toml.getText(),/\[targets\.app\][\s\S]*?deps\s*=\s*\[[^\]]*"math"/);
 assert.match(toml.getText(),/\[targets\.other\]\s*\nkind="exe"\s*\nsources=\["other.vyx"\]\s*\n/);
 assert.equal((toml.getText().match(/std:math/g)||[]).length,1);
 console.log('PASS VSCode native typed std.math changed live dirty manifest, preserved unsaved comment and isolated target');
 // Test completion acceptance without ';' first. The server completion command must execute on acceptance.
 const line=new vscode.Position(2,0);ed.selection=new vscode.Selection(line,line);await vscode.commands.executeCommand('type',{text:'use std.collec'});await wait(700);
 const at=ed.selection.active;const candidate=await until(async()=>{const list=await vscode.commands.executeCommand('vscode.executeCompletionItemProvider',uri,at);return list?.items.find(i=>name(i)==='std.collections');},'actual std.collections completion');
 assert.ok(candidate.command&&candidate.command.command==='vyx.addSdkDependency','completion command missing');
 await vscode.commands.executeCommand('editor.action.triggerSuggest');await wait(800);await vscode.commands.executeCommand('acceptSelectedSuggestion');
 await until(()=>src.getText().includes('use std.collections'),'host did not accept module completion');
 await until(()=>toml.getText().includes('std:collections'),'completion acceptance did not update live manifest before semicolon');
 if(process.env.VYX_HOST_TRACE)await until(()=>trace().some(x=>x.direction==='client'&&x.msg.method==='workspace/executeCommand'&&x.msg.params.command==='vyx.addSdkDependency'),'native editor did not execute completion command');
 assert.equal((toml.getText().match(/std:collections/g)||[]).length,1);
 await vscode.commands.executeCommand('type',{text:';'});await wait(1000);
 assert.equal((toml.getText().match(/std:collections/g)||[]).length,1);
 console.log('PASS VSCode actual native suggestion acceptance executes completion command and remains idempotent when semicolon added');
 assert.ok(await toml.save());assert.ok(await src.save());
 assert.ok(!fs.readFileSync(vscode.Uri.joinPath(root,'unrelated.toml').fsPath,'utf8').includes('std:'));
 console.log('PASS VSCode actual autoimport host test');
}
module.exports={run};
