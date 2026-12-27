const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const tm=require('vscode-textmate'),onig=require('vscode-oniguruma');
test('TextMate grammar tokenizes actual Vyx source',async()=>{
 const wasm=fs.readFileSync(require.resolve('vscode-oniguruma/release/onig.wasm'));
 await onig.loadWASM(wasm.buffer.slice(wasm.byteOffset,wasm.byteOffset+wasm.byteLength));
 const registry=new tm.Registry({onigLib:Promise.resolve({createOnigScanner:s=>new onig.OnigScanner(s),createOnigString:s=>new onig.OnigString(s)}),loadGrammar:async s=>s==='source.vyx'?tm.parseRawGrammar(fs.readFileSync(path.join(__dirname,'../syntaxes/vyx.tmLanguage.json'),'utf8'),'vyx.json'):null});
 const g=await registry.loadGrammar('source.vyx'),line='pub fn answer()->i32{return 42;} // fn fake';
 const tokens=g.tokenizeLine(line,tm.INITIAL).tokens;
 for(const [word,scope] of [['answer','entity.name.function.vyx'],['i32','support.type.primitive.vyx'],['42','constant.numeric.vyx'],['fn fake','comment.line.double-slash.vyx']])assert.ok(tokens.some(t=>line.slice(t.startIndex,t.endIndex).includes(word)&&t.scopes.includes(scope)),word);
 assert.ok(g.tokenizeLine('/* outer /* nested */ rest */ fn f()',tm.INITIAL).tokens.some(t=>t.scopes.includes('entity.name.function.vyx')));
});
