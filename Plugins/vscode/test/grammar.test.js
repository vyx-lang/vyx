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
 const source=['struct Counter<T> {','  n: T, value: i32','}', 'fn add<T>(input: Counter,',' n: i32) -> Counter {','  let total: Counter = input;','  var result = total.value;','  result = add(2) + total.read();','  print("fn fake()"); // call()','  return total;','}'];
 const expected=[
 [0,'Counter','entity.name.type.struct.vyx'],[0,'T','entity.name.type.parameter.vyx'],[1,'n','variable.other.property.vyx'],[1,'value','variable.other.property.vyx'],[1,'T','entity.name.type.vyx'],
 [3,'add','entity.name.function.vyx'],[3,'T','entity.name.type.parameter.vyx'],[3,'input','variable.parameter.vyx'],[3,'Counter','entity.name.type.vyx'],[4,'n','variable.parameter.vyx'],[4,'Counter','entity.name.type.vyx'],
 [5,'total','variable.other.readwrite.vyx'],[5,'Counter','entity.name.type.vyx'],[6,'result','variable.other.readwrite.vyx'],[6,'value','variable.other.property.vyx'],[7,'add','entity.name.function.call.vyx'],[7,'read','entity.name.function.member.vyx'],[8,'print','support.function.vyx'],[8,'fn fake()','string.quoted.double.vyx'],[8,'call()','comment.line.double-slash.vyx']];
 let stack=tm.INITIAL;const actual=source.map(line=>{const t=g.tokenizeLine(line,stack);stack=t.ruleStack;return t.tokens;});
 for(const [row,word,scope] of expected){const start=source[row].indexOf(word);assert.ok(actual[row].some(t=>t.startIndex<=start&&t.endIndex>=start+word.length&&t.scopes.includes(scope)),row+': '+word+' expected '+scope+' got '+JSON.stringify(actual[row]));}
 // Both IDEs receive byte-identical fallback grammar.
 assert.deepEqual(fs.readFileSync(path.join(__dirname,'../syntaxes/vyx.tmLanguage.json')),fs.readFileSync(path.join(__dirname,'../../visualstudio/Grammars/vyx.tmLanguage.json')));
 const expr='sum(left: total, right: n) + (a < b > (c));';
 const lexical=g.tokenizeLine(expr,tm.INITIAL).tokens;
 for(const word of ['total','n']){const start=expr.indexOf(word);assert.ok(!lexical.some(t=>t.startIndex<=start&&t.endIndex>=start+word.length&&t.scopes.includes('entity.name.type.vyx')),'Named argument value must not be styled type: '+word);}
 const a=expr.indexOf('a <');assert.ok(!lexical.some(t=>t.startIndex<=a&&t.endIndex>a&&t.scopes.includes('entity.name.function.call.vyx')),'Comparison must not be styled generic call');
 const snippets=JSON.parse(fs.readFileSync(path.join(__dirname,'../snippets/vyx.json'),'utf8'));
 for(const entry of Object.values(snippets))assert.ok(!JSON.stringify(entry.body).includes('\\\\$'));
 assert.ok(snippets['Print text'].body.includes('$'+'{1:message}'));

});
