"""Real LSP large module completion and reverse-closure rename regression."""
import argparse
import os
from pathlib import Path
import tempfile

from lsp import Client


def verify(compiler, root, env, functions):
    src = root / 'src'
    src.mkdir()
    head = src / 'head.vyx'
    tail = src / 'tail.vyx'
    consumer = src / 'consumer.vyx'
    half = functions // 2
    name = f'func_{functions - 1:05d}'
    head.write_text('module bulk;\n' + ''.join(
        f'pub fn func_{i:05d}()->i32{{return {i};}}\n' for i in range(half)), encoding='utf-8')
    tail.write_text('module bulk;\n' + ''.join(
        f'pub fn func_{i:05d}()->i32{{return {i};}}\n' for i in range(half, functions)), encoding='utf-8')
    source = f'module consumer;\nuse bulk;\nfn main()->i32{{return bulk.{name}();}}\n'
    consumer.write_text(source, encoding='utf-8')
    # More than the old 256-file inventory cap; a semantic error in a wholly
    # unrelated module must not poison the proven reverse import closure.
    others = []
    for i in range(260):
        path = src / f'unrelated_{i:03d}.vyx'
        prefix = f'module unrelated_{i:03d};\n'
        if i == 259:
            prefix += 'fn invalid()->i32{return missing_name;}\n'
        else:
            prefix += f'pub fn marker_{i:03d}()->i32{{return {i};}}\n'
        path.write_text(prefix, encoding='utf-8')
        others.append(path)
    inventory = ','.join(f'"src/{p.name}"' for p in others)
    (root / 'Vyx.toml').write_text(
        '[project]\nname="lsp_semantic_scale"\ndefault="consumer"\n'
        '[targets.bulk]\nkind="static"\nsources=["src/head.vyx","src/tail.vyx"]\n'
        '[targets.consumer]\nsources=["src/consumer.vyx"]\ndeps=["bulk"]\n'
        f'[targets.unrelated]\nkind="static"\nsources=[{inventory}]\n', encoding='utf-8')
    c = Client(compiler, root, env)
    uri = consumer.as_uri()
    try:
        init = c.request(1, 'initialize', {'processId': None, 'rootUri': root.as_uri(),
                         'capabilities': {'workspace': {'workspaceEdit': {'documentChanges': True}}}})
        assert init['result']['capabilities']['completionProvider']
        c.notify('initialized', {})
        c.notify('textDocument/didOpen', {'textDocument': {'uri': uri, 'languageId': 'vyx',
                                                         'version': 1, 'text': source}})
        assert c.diagnostics(uri, 1) == []
        col = source.splitlines()[2].index(name)
        doc = {'textDocument': {'uri': uri}, 'position': {'line': 2, 'character': col}}
        definition = c.request(2, 'textDocument/definition', doc)['result']
        assert definition['uri'] == tail.as_uri(), definition
        assert definition['range']['start']['line'] == functions - half, definition
        doc_prefix = {**doc, 'position': {'line': 2, 'character': col + 5}}
        reply = c.request(3, 'textDocument/completion', doc_prefix)['result']
        items = reply['items'] if isinstance(reply, dict) else reply
        labels = [x['label'] for x in items]
        assert name in labels and len(labels) == len(set(labels)), (name, len(labels), labels[-5:])
        if functions <= 2048:
            assert len(labels) == functions and not isinstance(reply, dict), (len(labels), functions)
        else:
            assert len(labels) == 2048 and reply['isIncomplete'] is True, (len(labels), reply.keys())
        # Full tail-specific prefix must find the actual symbol even when the
        # candidate's declaration index is much larger than the output cap.
        doc_exact = {**doc, 'position': {'line': 2, 'character': col + len(name)}}
        result = c.request(4, 'textDocument/completion', doc_exact)['result']
        assert [x['label'] for x in result] == [name], result
        refs = c.request(5, 'textDocument/references', {**doc, 'context': {'includeDeclaration': True}})['result']
        assert len(refs) == 2 and {x['uri'] for x in refs} == {uri, tail.as_uri()}, refs
        rename = c.request(6, 'textDocument/rename', {**doc, 'newName': 'renamed_tail'})['result']['documentChanges']
        assert {x['textDocument']['uri'] for x in rename} == {uri, tail.as_uri()}, rename
        assert all(len(x['edits']) == 1 and x['edits'][0]['newText'] == 'renamed_tail' for x in rename), rename
        assert consumer.read_text(encoding='utf-8') == source
        assert name in tail.read_text(encoding='utf-8')
        assert c.request(7, 'shutdown')['result'] is None
        c.notify('exit')
        assert c.proc.wait(timeout=10) == 0
    finally:
        c.close()
    print(f'LSP semantic scale: {functions} real functions, 263 files, exact tail navigation/completion and reverse-closure rename passed')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--compiler', type=Path, required=True)
    p.add_argument('--clang')
    p.add_argument('--functions', type=int, default=310)
    a = p.parse_args()
    if a.functions < 202:
        p.error('--functions must exceed old 200-item cutoff')
    env = os.environ.copy()
    if a.clang:
        env['VYX_CLANG'] = a.clang
    with tempfile.TemporaryDirectory(prefix='vyx-lsp-semantic-scale-') as tmp:
        verify(a.compiler.resolve(), Path(tmp), env, a.functions)