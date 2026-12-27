const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path'),{pathToFileURL}=require('node:url'),{spawn}=require('node:child_process');
const {createMessageConnection,StreamMessageReader,StreamMessageWriter}=require('vscode-jsonrpc/node');
test('actual Vyx LSP via JSON-RPC library',{skip:!process.env.VYX_TEST_COMPILER,timeout:45000},async()=>{
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'vyx-vscode-lsp-'));
 const core=require('../core'),launch=core.protocolLaunch(core.resolveCompiler(process.env.VYX_TEST_COMPILER));
 const proc=spawn(launch.command,['lsp'],{cwd:root,stdio:'pipe',env:launch.env});
 let stderr='';proc.stderr.on('data',d=>stderr+=d);
 const rpc=createMessageConnection(new StreamMessageReader(proc.stdout),new StreamMessageWriter(proc.stdin));
 let resolveDiag;rpc.onNotification('textDocument/publishDiagnostics',p=>resolveDiag?.(p));rpc.onRequest('client/registerCapability',()=>null);rpc.listen();
 const wait=()=>new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(new Error('Diagnostic timeout '+stderr)),12000);resolveDiag=p=>{clearTimeout(timer);resolveDiag=undefined;resolve(p);};});
 const uri=pathToFileURL(path.join(root,'test.vyx')).href,doc={uri};
 const source='module test;\nfn main()->i32{var x=1; x=x+2;return x;}\n';
 try{
 const init=await rpc.sendRequest('initialize',{processId:process.pid,rootUri:pathToFileURL(root).href,capabilities:{workspace:{workspaceFolders:true,didChangeWatchedFiles:{dynamicRegistration:true}}}});
 assert.ok(init.capabilities.renameProvider);await rpc.sendNotification('initialized',{});
 let d=wait();await rpc.sendNotification('textDocument/didOpen',{textDocument:{uri,languageId:'vyx',version:1,text:source.replace('return x','return true')}});assert.ok((await d).diagnostics.some(x=>x.severity===1));
 d=wait();await rpc.sendNotification('textDocument/didChange',{textDocument:{uri,version:2},contentChanges:[{text:source}]});assert.deepEqual((await d).diagnostics,[]);
 const position={line:1,character:source.split('\n')[1].lastIndexOf('x')};
 const ask=(method,extra={})=>rpc.sendRequest('textDocument/'+method,{textDocument:doc,position,...extra});
 assert.ok((await ask('hover'))?.contents);const completion=await ask('completion');assert.ok(Array.isArray(completion)||completion.items);
 const definition=await ask('definition');assert.ok(definition?.range||definition?.length);assert.ok((await ask('references',{context:{includeDeclaration:true}})).length>=2);
 assert.ok(await ask('prepareRename'));const renamed=await ask('rename',{newName:'value'});assert.ok(renamed.changes||renamed.documentChanges);
 assert.ok((await rpc.sendRequest('textDocument/formatting',{textDocument:doc,options:{tabSize:4,insertSpaces:true}})).length);
 assert.ok((await rpc.sendRequest('textDocument/documentSymbol',{textDocument:doc})).some(x=>x.name==='main'));
 await rpc.sendRequest('shutdown');await rpc.sendNotification('exit');
 const rc=await new Promise(resolve=>{if(proc.exitCode!==null)resolve(proc.exitCode);else proc.once('exit',resolve);});assert.equal(rc,0);
 }finally{rpc.dispose();if(proc.exitCode===null)proc.kill();fs.rmSync(root,{recursive:true,force:true});}
});
