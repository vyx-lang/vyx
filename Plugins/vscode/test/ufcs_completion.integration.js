"use strict";
const vscode=require('vscode'),assert=require('node:assert/strict'),fs=require('node:fs');
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
function trace(){try{return fs.readFileSync(process.env.VYX_HOST_TRACE,'utf8').trim().split('\n').filter(Boolean).map(JSON.parse)}catch{return []}}
async function until(fn,msg,ms=20000){const end=Date.now()+ms;while(Date.now()<end){const v=fn();if(v)return v;await sleep(100);}throw Error(msg);}
async function run(){
 const ext=vscode.extensions.getExtension('vyx-lang.vyx-language');await ext.activate();
 const uri=vscode.Uri.joinPath(vscode.workspace.workspaceFolders[0].uri,'main.vyx');const doc=await vscode.workspace.openTextDocument(uri);const ed=await vscode.window.showTextDocument(doc);
 const base=doc.getText();await sleep(1000);
 const cases=[['m3.to_string()','m3','.','to_string','to_str'],['m3.to_string()','m3','.to','to_string','_str']];
 for(const [original,receiver,trigger,candidate,prefix] of cases){
   const source=base.replace(original,receiver);assert.ok(await ed.edit(b=>b.replace(new vscode.Range(doc.positionAt(0),doc.positionAt(doc.getText().length)),source)));
   const offset=base.indexOf(original)+receiver.length;ed.selection=new vscode.Selection(doc.positionAt(offset),doc.positionAt(offset));await sleep(400);
   const before=trace().length;await vscode.commands.executeCommand('type',{text:'.'});
   const pos=ed.selection.active;
   const proof=await until(()=>{const rows=trace().slice(before);for(const row of rows){const msg=row.msg;if(row.direction!=='client'||msg.method!=='textDocument/completion'||msg.params.position.line!==pos.line||msg.params.position.character!==pos.character)continue;const response=rows.find(x=>x.direction==='server'&&x.msg.id===msg.id)?.msg.result;const items=Array.isArray(response)?response:response?.items;if(items?.some(i=>i.label===candidate))return {params:msg.params,items};}},'Natural trigger missing '+receiver+trigger);
   const candidates=proof.items.filter(i=>i.label===candidate);assert.equal(candidates.length,1);
   const item=candidates[0];assert.ok(item.detail.includes('String')&&/m:\s*Matrix/.test(item.detail)&&!item.detail.includes('self'),JSON.stringify(item));assert.equal(item.textEdit.newText,'to_string()');
   assert.ok(!proof.items.some(i=>['print','MyStruct','main','mat','mat2','m3'].includes(i.label)),JSON.stringify(proof.items.map(i=>i.label)));
   if(trigger==='.')assert.ok(proof.items.some(i=>i.label==='matmul'),'Matrix method missing');
   console.log('UFCS_AUTO_RPC',JSON.stringify({receiver,trigger,context:proof.params.context,labels:proof.items.map(i=>i.label),item}));
   if(trigger===' .to'.trim()){await vscode.commands.executeCommand('type',{text:'to'});await sleep(400);assert.ok(doc.getText().includes('m3.to'));console.log('UFCS_TYPED_PREFIX m3.to (client may filter previously returned completion list)');}
   await vscode.commands.executeCommand('type',{text:prefix});await sleep(650);await vscode.commands.executeCommand('acceptSelectedSuggestion');
   await until(()=>doc.getText().includes(receiver+'.'+candidate+'('),'Native acceptance missed callable parentheses');
   await sleep(100);assert.equal(doc.getText(),base,'Accepted source not equal to valid fixture');console.log('UFCS_ACCEPT PASS '+receiver+trigger+candidate);
 }
 assert.ok(await doc.save());console.log('VYX_REAL_UFCS PASS exact user source natural dot and prefix acceptance');
}
module.exports={run};
