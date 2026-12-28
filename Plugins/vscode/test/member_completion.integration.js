"use strict";
const vscode=require('vscode'),assert=require('node:assert/strict'),fs=require('node:fs');
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
function trace(){try{return fs.readFileSync(process.env.VYX_HOST_TRACE,'utf8').trim().split('\n').filter(Boolean).map(JSON.parse)}catch{return []}}
async function until(fn,msg,ms=20000){const end=Date.now()+ms;while(Date.now()<end){const v=fn();if(v)return v;await sleep(100);}throw Error(msg);}
async function run(){
 const ext=vscode.extensions.getExtension('vyx-lang.vyx-language');await ext.activate();
 const uri=vscode.Uri.joinPath(vscode.workspace.workspaceFolders[0].uri,'main.vyx');const doc=await vscode.workspace.openTextDocument(uri);const ed=await vscode.window.showTextDocument(doc);
 const base=doc.getText();await sleep(1000);
 const cases=[['Matrix<f32,3,3>::zeros()','Matrix<f32,3,3>','::','zeros','zer','rows'],['mat.rows()','mat','.','rows','rows','zeros'],['Holder<i32>::make(7)','Holder<i32>','::','make','mak','read'],['h.read()','h','.','read','rea','make']];
 for(const [original,receiver,trigger,candidate,prefix,forbidden] of cases){
   const source=base.replace(original,receiver);assert.ok(await ed.edit(b=>b.replace(new vscode.Range(doc.positionAt(0),doc.positionAt(doc.getText().length)),source)));
   const offset=base.indexOf(original)+receiver.length;ed.selection=new vscode.Selection(doc.positionAt(offset),doc.positionAt(offset));await sleep(400);
   const before=trace().length;for(const ch of trigger)await vscode.commands.executeCommand('type',{text:ch});
   const pos=ed.selection.active;
   const proof=await until(()=>{const rows=trace().slice(before);for(const row of rows){const msg=row.msg;if(row.direction!=='client'||msg.method!=='textDocument/completion'||msg.params.position.line!==pos.line||msg.params.position.character!==pos.character)continue;const response=rows.find(x=>x.direction==='server'&&x.msg.id===msg.id)?.msg.result;const items=Array.isArray(response)?response:response?.items;if(items?.some(i=>i.label===candidate))return {params:msg.params,items};}},'Natural trigger missing '+receiver+trigger);
   assert.ok(!proof.items.some(i=>[forbidden,'print','Holder','main'].includes(i.label)),JSON.stringify(proof.items.map(i=>i.label)));
   if(candidate==='rows')assert.ok(proof.items.some(i=>i.label==='matmul'),'Matrix matmul missing');if(candidate==='zeros')assert.ok(proof.items.some(i=>i.label==='from'),'Matrix from missing');
   console.log('MEMBER_AUTO_RPC',JSON.stringify({receiver,trigger,context:proof.params.context,labels:proof.items.map(i=>i.label)}));
   await vscode.commands.executeCommand('type',{text:prefix});await sleep(650);await vscode.commands.executeCommand('acceptSelectedSuggestion');
   await until(()=>doc.getText().includes(receiver+trigger+candidate+'('),'Native acceptance missed callable parentheses');
   if(candidate==='make'){assert.ok(!ed.selection.isEmpty,'Argument placeholder not selected');await vscode.commands.executeCommand('type',{text:'7'});await vscode.commands.executeCommand('jumpToNextSnippetPlaceholder');}
   await sleep(100);assert.equal(doc.getText(),base,'Accepted source not equal to valid fixture');console.log('MEMBER_ACCEPT PASS '+receiver+trigger+candidate);
 }
 assert.ok(await doc.save());console.log('VYX_REAL_MEMBER PASS all four natural trigger and native suggestion acceptance');
}
module.exports={run};
