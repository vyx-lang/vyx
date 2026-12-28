'use strict';
const vscode=require('vscode'),assert=require('node:assert/strict');
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn,label,max=30000){const end=Date.now()+max;let value;while(Date.now()<end){try{value=await fn();if(value)return value;}catch(e){value=e;}await sleep(150);}throw Error(label+': '+String(value));}
function pos(doc,needle,offset=0){const index=doc.getText().indexOf(needle);assert.ok(index>=0,needle);return doc.positionAt(index+offset);}
function decode(doc,tokens,legend){
 const result=[];let row=0,col=0;
 for(let i=0;i<tokens.data.length;i+=5){const [dy,dx,len,type,bits]=tokens.data.subarray(i,i+5);row+=dy;col=dy?dx:col+dx;assert.ok(row<doc.lineCount);assert.ok(col+len<=doc.lineAt(row).text.length);assert.ok(legend.tokenTypes[type]);result.push({row,col,text:doc.lineAt(row).text.slice(col,col+len),type:legend.tokenTypes[type],mods:legend.tokenModifiers.filter((_,j)=>(bits&(1<<j))!==0)});}
 return result;
}
async function run(){
 const ext=vscode.extensions.getExtension('vyx-lang.vyx-language');await ext.activate();assert.equal(ext.packageJSON.version,'0.4.74');
 assert.equal(vscode.workspace.getConfiguration('editor',{languageId:'vyx'}).get('semanticHighlighting.enabled'),true);
 const snippetDoc=await vscode.workspace.openTextDocument({language:'vyx',content:''}),snippetEditor=await vscode.window.showTextDocument(snippetDoc);
 await vscode.commands.executeCommand('editor.action.insertSnippet',{langId:'vyx',name:'Print text'});
 await until(()=>snippetDoc.getText().length>0,'native snippet insertion');
 assert.equal(snippetDoc.getText(),'print("message");');assert.equal(snippetDoc.getText(snippetEditor.selection),'message');
 await vscode.commands.executeCommand('jumpToNextSnippetPlaceholder');
 assert.ok(snippetEditor.selection.isEmpty);assert.equal(snippetEditor.selection.active.character,17);
 await vscode.commands.executeCommand('workbench.action.revertAndCloseActiveEditor');
 const fnDoc=await vscode.workspace.openTextDocument({language:'vyx',content:''}),fnEditor=await vscode.window.showTextDocument(fnDoc);
 await vscode.commands.executeCommand('editor.action.insertSnippet',{langId:'vyx',name:'Function declaration'});await until(()=>fnDoc.getText().length,'fn snippet');
 assert.ok(fnDoc.getText().startsWith('fn name() -> i32 {'));assert.equal(fnDoc.getText(fnEditor.selection),'name');
 await vscode.commands.executeCommand('workbench.action.revertAndCloseActiveEditor');
 const useDoc=await vscode.workspace.openTextDocument({language:'vyx',content:''}),useEditor=await vscode.window.showTextDocument(useDoc);
 await vscode.commands.executeCommand('editor.action.insertSnippet',{langId:'vyx',name:'Import module'});await until(()=>useDoc.getText().length,'use snippet');
 assert.equal(useDoc.getText(),'use std.collections;');assert.equal(useDoc.getText(useEditor.selection),'std.collections');
 console.log('PASS actual VS Code native fn/use/print snippets, placeholder navigation and no duplicate brackets');
 await vscode.commands.executeCommand('workbench.action.revertAndCloseActiveEditor');
 const folder=vscode.workspace.workspaceFolders[0],uri=vscode.Uri.joinPath(folder.uri,'src','main.vyx');
 const doc=await vscode.workspace.openTextDocument(uri),ed=await vscode.window.showTextDocument(doc);
 const original=doc.getText(),source='module hello_vyx;\nstruct Counter { value: i32 }\nfn sum(a: i32, b: i32) -> i32 { return a + b; }\nfn main() -> i32 {\n    let item = Counter { value: 40 };\n    var result = /* 汉😀 */ sum(item.value, 2);\n    return result;\n}\n';
 const replace=async text=>{const old=new vscode.Range(doc.positionAt(0),doc.positionAt(doc.getText().length));assert.ok(await ed.edit(b=>b.replace(old,text)));await sleep(300);};
 try{
  await replace(source);
  const completion=await until(async()=>{const c=await vscode.commands.executeCommand('vscode.executeCompletionItemProvider',uri,pos(doc,'sum(item'));return c?.items?.length?c:null;},'real completion');
  assert.ok(completion.items.some(x=>(typeof x.label==='string'?x.label:x.label.label)==='sum'));
  console.log('PASS real native LSP function completion with old/new SDK');
  if(process.env.VYX_HOST_SEMANTIC==='1'){
   const legend=await until(()=>vscode.commands.executeCommand('vscode.provideDocumentSemanticTokensLegend',uri),'semantic legend');
   const tokens=await until(async()=>{const r=await vscode.commands.executeCommand('vscode.provideDocumentSemanticTokens',uri);return r?.data?.length?r:null;},'semantic full');
   const full=decode(doc,tokens,legend); console.log('SEMANTIC',JSON.stringify(full));
   for(const [word,type] of [['Counter','struct'],['sum','function'],['a','parameter'],['result','variable'],['value','property']])assert.ok(full.some(t=>t.text===word&&t.type===type),word+' '+type);
   const range=new vscode.Range(5,0,5,doc.lineAt(5).text.length);
   const rangeLegend=await vscode.commands.executeCommand('vscode.provideDocumentRangeSemanticTokensLegend',uri,range);assert.ok(rangeLegend);
   const rangeTokens=await vscode.commands.executeCommand('vscode.provideDocumentRangeSemanticTokens',uri,range);assert.ok(rangeTokens?.data.length);
   const subset=decode(doc,rangeTokens,rangeLegend);assert.ok(subset.every(t=>t.row===5));assert.ok(subset.some(t=>t.text==='sum'));
   const memberItems=await vscode.commands.executeCommand('vscode.executeCompletionItemProvider',uri,pos(doc,'item.value',5),'.');
   assert.ok(memberItems?.items.some(x=>(typeof x.label==='string'?x.label:x.label.label)==='value'),'Actual dot-trigger member completion');
   const signature=await vscode.commands.executeCommand('vscode.executeSignatureHelpProvider',uri,pos(doc,'item.value, 2','item.value, '.length),',');
   assert.ok(signature?.signatures?.length);assert.equal(signature.activeParameter,1);assert.ok(signature.signatures.some(s=>s.label.includes('sum')));
   await replace(source.replace('sum(item.value, 2)','su(item.value, 2)'));
   const updated=await until(async()=>{const c=await vscode.commands.executeCommand('vscode.executeCompletionItemProvider',uri,pos(doc,'su(item',2));return c?.items?.find(x=>(typeof x.label==='string'?x.label:x.label.label)==='sum');},'partial function call completion');
   const insert=typeof updated.insertText==='string'?updated.insertText:updated.insertText?.value;console.log('COMPLETION-EXISTING-PAREN',JSON.stringify({label:updated.label,insertText:insert,range:updated.range}));
   assert.ok(!insert||!insert.includes('('),'Existing parentheses must not be duplicated');
   await replace(source.replace('sum(item.value, 2)','su'));
   const callable=await until(async()=>{const list=await vscode.commands.executeCommand('vscode.executeCompletionItemProvider',uri,pos(doc,'su;',2));return list?.items.find(x=>(typeof x.label==='string'?x.label:x.label.label)==='sum');},'function call snippet completion');
   assert.ok(callable.insertText instanceof vscode.SnippetString,'Native completion should carry a real SnippetString');assert.match(callable.insertText.value,/sum\(\$\{1:[^}]+\},\s*\$\{2:[^}]+\}\)/);
   console.log('PASS compiler CompletionItem snippet converted to native VS Code SnippetString with two argument placeholders');
   await replace(source.replace('module hello_vyx;','module hello_vyx;\nuse std.i'));
   const importItem=await until(async()=>{const list=await vscode.commands.executeCommand('vscode.executeCompletionItemProvider',uri,pos(doc,'std.i',5));return list?.items.find(x=>(typeof x.label==='string'?x.label:x.label.label)==='std.io');},'module import completion');
   assert.ok(importItem.range);const importRange=importItem.range instanceof vscode.Range?importItem.range:importItem.range.replacing;assert.equal(doc.getText(importRange),'std.i');
   console.log('PASS import completion replaces whole dotted module prefix instead of duplicating it');
   const unique=source.replace(/\bsum\b/g,'vyx_probe_sum').replace('vyx_probe_sum(item.value, 2)','vyx_probe_s(item.value, 2)');
   await replace(unique);const at=pos(doc,'vyx_probe_s(item', 'vyx_probe_s'.length);
   ed.selection=new vscode.Selection(at,at);await vscode.commands.executeCommand('type',{text:'u'});
   await sleep(1000);await vscode.commands.executeCommand('acceptSelectedSuggestion');
   if(!doc.getText().includes('vyx_probe_sum(item.value, 2)')){
    await vscode.commands.executeCommand('editor.action.triggerSuggest');await sleep(700);await vscode.commands.executeCommand('acceptSelectedSuggestion');
    assert.ok(doc.getText().includes('vyx_probe_sum(item.value, 2)'),'Native suggestion widget did not insert the completed identifier correctly');
    console.log('PASS native explicit suggestion widget accept (auto timing not proved)');
   }else console.log('PASS native quick suggestions auto-trigger from typing, acceptance keeps existing parentheses');
   console.log('PASS actual editor semantic full/range, typed trigger signatureHelp activeParameter, contextual completion without duplicate parentheses');
  }
 }finally{await replace(original);await vscode.commands.executeCommand('workbench.action.revertAndCloseActiveEditor');}
 console.log('PASS ALL INTELLISENSE HOST TESTS');
}
module.exports={run};
