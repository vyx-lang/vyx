"""Real VS SDK Connection bridge test for the new semantic IntelliSense capabilities."""
import argparse
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
from lsp import Client

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--bridge', required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='vyx-vs-semantic-') as folder:
        root = Path(folder)
        f = root / 'main.vyx'
        source = '''module sem;
struct Counter { value: i32 }
fn sum(a: i32, b: i32) -> i32 { return a + b; }
fn main() -> i32 {
    let item = Counter { value: 40 };
    var result = sum(item.value, 2);
    return result;
}
'''
        f.write_text(source, encoding='utf-8')
        c = Client(args.bridge, root, os.environ.copy())
        try:
            capabilities = {'textDocument': {'completion': {'completionItem': {'snippetSupport': True}}, 'signatureHelp': {'signatureInformation': {'parameterInformation': {'labelOffsetSupport': True}, 'activeParameterSupport': True}}, 'semanticTokens': {'requests': {'full': {'delta': True}, 'range': True}, 'tokenTypes': ['namespace','type','class','enum','interface','struct','typeParameter','parameter','variable','property','enumMember','event','function','method','macro','keyword','modifier','comment','string','number','regexp','operator','decorator'], 'tokenModifiers': ['declaration','definition','readonly','static','deprecated','abstract','async','modification','documentation','defaultLibrary','functionCall','mutable'], 'formats': ['relative']}}}
            init = c.request(1, 'initialize', {'rootUri': root.as_uri(), 'capabilities': capabilities})['result']['capabilities']
            provider = init['semanticTokensProvider']
            assert provider.get('full') and provider.get('range') and init['signatureHelpProvider']
            assert '.' in init['completionProvider']['triggerCharacters']
            c.notify('initialized', {})
            uri = f.as_uri()
            doc = {'uri': uri}
            c.notify('textDocument/didOpen', {'textDocument': {'uri': uri,'languageId':'vyx','version':1,'text':source}})
            c.diagnostics(uri,1)
            result = c.request(2,'textDocument/semanticTokens/full',{'textDocument':doc})['result']
            legend=provider['legend']['tokenTypes']
            modifiers=provider['legend']['tokenModifiers']; row=col=0; decoded=[]; lines=source.splitlines(); token_mods=[]
            for dy,dx,n,t,m in zip(*[iter(result['data'])]*5):
                row+=dy;col=dx if dy else col+dx
                word=lines[row][col:col+n];decoded.append((word,legend[t]));token_mods.append((word,row,[name for i,name in enumerate(modifiers) if m&(1<<i)]))
            for item in [('Counter','struct'),('sum','function'),('a','parameter'),('result','variable'),('value','property')]:
                assert item in decoded, (item, decoded)
            print('Semantic',len(decoded),'tokens; kinds:',','.join(sorted({kind for _,kind in decoded})))
            if 'functionCall' in modifiers: assert any(word=='sum' and row==5 and 'functionCall' in mods for word,row,mods in token_mods),token_mods
            if 'declaration' in modifiers: assert any(word=='sum' and row==2 and 'declaration' in mods for word,row,mods in token_mods),token_mods
            range_result=c.request(3,'textDocument/semanticTokens/range',{'textDocument':doc,'range':{'start':{'line':5,'character':0},'end':{'line':6,'character':0}}})['result']
            assert range_result['data']
            signature=c.request(4,'textDocument/signatureHelp',{'textDocument':doc,'position':{'line':5,'character':source.splitlines()[5].index('2')},'context':{'triggerKind':2,'triggerCharacter':',','isRetrigger':False}})['result']
            assert signature['signatures'] and signature['activeParameter']==1, signature
            result=c.request(5,'textDocument/completion',{'textDocument':doc,'position':{'line':5,'character':source.splitlines()[5].index('item.value')+5},'context':{'triggerKind':2,'triggerCharacter':'.'}})['result']
            items=result.get('items',[]) if isinstance(result,dict) else result
            assert any(item['label']=='value' for item in items), items
            def complete(text, version, line, prefix):
                c.notify('textDocument/didChange',{'textDocument':{'uri':uri,'version':version},'contentChanges':[{'text':text}]})
                c.diagnostics(uri,version)
                col=text.splitlines()[line].index(prefix)+len(prefix)
                response=c.request(10+version,'textDocument/completion',{'textDocument':doc,'position':{'line':line,'character':col}})['result']
                return response.get('items',[]) if isinstance(response,dict) else response
            before=source.replace('sum(item.value, 2)','su(item.value, 2)')
            found=next(x for x in complete(before,2,5,'= su') if x['label']=='sum')
            assert '(' not in found.get('insertText','sum'),found
            bare=source.replace('sum(item.value, 2)','su')
            found=next(x for x in complete(bare,3,5,'= su') if x['label']=='sum')
            assert found.get('insertTextFormat')==2 and '${1:a}' in found.get('insertText','') and '${2:b}' in found.get('insertText',''),found
            imp=source.replace('module sem;','module sem;\nuse std.i')
            found=next(x for x in complete(imp,4,1,'std.i') if x['label']=='std.io')
            assert found.get('textEdit',{}).get('newText')=='std.io',found
            assert found['textEdit']['range']['start']['character']==4 and found['textEdit']['range']['end']['character']==9,found
            assert c.request(6,'shutdown')['result'] is None
            c.notify('exit')
            assert c.proc.wait(timeout=10)==0
            print('PASS actual Visual Studio SDK Connection semantic full/range, method trigger completion, signatureHelp, argument snippets and existing parentheses, dotted import text edit')
        finally:
            c.close()

if __name__=='__main__':
    main()
