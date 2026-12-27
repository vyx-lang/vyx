"""Exact native semantic cache across workers, restarts, and dependency edits."""
import argparse
import os
from pathlib import Path
import tempfile
import threading
import time

from lsp import Client

try:
    import psutil
except ImportError:
    psutil = None


def observed_request(client, ident, method, params):
    """Measure actual grandchild compiler invocations, never mock the cache."""
    seen = set()
    stop = threading.Event()
    ready = threading.Event()

    def watch():
        if psutil is None:
            ready.set()
            return
        parent = psutil.Process(client.proc.pid)
        ready.set()
        while not stop.is_set():
            try:
                for proc in parent.children(recursive=True):
                    try:
                        argv = proc.cmdline()
                        if '--emit=lsp-index' in argv:
                            seen.add(proc.pid)
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        continue
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                break
            stop.wait(.003)

    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    ready.wait(timeout=3)
    start = time.monotonic()
    try:
        reply = client.request(ident, method, params)
        assert 'result' in reply, reply
        return reply['result'], seen, time.monotonic() - start
    finally:
        stop.set()
        thread.join(timeout=5)


def verify(compiler, root, env, require_observation):
    dep = root / 'dep.vyx'
    consumer = root / 'consumer.vyx'
    extra = root / 'extra.vyx'
    # Ensure the cold compiler subprocess survives long enough to observe
    # (hundreds of genuine declarations, not a synthetic sleep).
    dep_text = 'module dep;\n' + ''.join(f'pub fn filler_{i:04d}()->i32{{return {i};}}\n'
                                          for i in range(600)) + 'pub fn answer()->i32{return 42;}\n'
    use_text = 'module consumer;\nuse dep;\nfn main()->i32{return dep.answer();}\n'
    dep.write_text(dep_text, encoding='utf-8')
    consumer.write_text(use_text, encoding='utf-8')
    extra_text = 'module extra;\npub fn amount()->i32{return 42;}\n'
    extra.write_text(extra_text, encoding='utf-8')
    (root / 'Vyx.toml').write_text('[project]\nname="semcache"\ndefault="app"\n'
        '[targets.extra]\nkind="static"\nsources=["extra.vyx"]\n'
        '[targets.dep]\nkind="static"\nsources=["dep.vyx"]\ndeps=["extra"]\n'
        '[targets.app]\nsources=["consumer.vyx"]\ndeps=["dep"]\n', encoding='utf-8')
    uri = consumer.as_uri()
    params = {'textDocument': {'uri': uri}, 'position': {'line': 2, 'character': use_text.splitlines()[2].index('answer')}}
    samples = []

    def new_client(environment):
        client = Client(compiler, root, environment)
        try:
            assert client.request(1, 'initialize', {'processId': None, 'rootUri': root.as_uri(), 'capabilities': {}})['result']
            client.notify('initialized', {})
            # Build/refresh the real manifest catalog before exact semantic
            # queries; this also stabilizes dependency-order selection.
            assert client.request(2, 'workspace/symbol', {'query': 'answer'})['result']
            client.notify('textDocument/didOpen', {'textDocument': {'uri': uri, 'languageId': 'vyx', 'version': 1, 'text': use_text}})
            assert client.diagnostics(uri, 1) == []
            return client
        except Exception:
            client.close()
            raise

    def end_client(client):
        try:
            assert client.request(99, 'shutdown')['result'] is None
            client.notify('exit')
            assert client.proc.wait(timeout=10) == 0
        finally:
            client.close()

    def definition(client, ident, label, line, expected_spawn):
        result, pids, elapsed = observed_request(client, ident, 'textDocument/definition', params)
        assert result['uri'] == dep.as_uri() and result['range']['start'] == {'line': line, 'character': 7}, result
        samples.append((label, elapsed, sorted(pids)))
        if require_observation and expected_spawn is not None:
            assert bool(pids) is expected_spawn, samples[-1]
        return result

    c = new_client(env)
    try:
        definition(c, 3, 'cold', 601, True)
        definition(c, 4, 'warm_worker', 601, False)
    finally:
        end_client(c)
    c = new_client(env)
    try:
        definition(c, 3, 'warm_restart', 601, False)
        # Active text is unchanged. Closed dependency bytes alone must change
        # the key and produce a new source coordinate, not the prior result.
        dep.write_text('// inserted on disk\n' + dep_text, encoding='utf-8')
        definition(c, 4, 'disk_dependency_edit', 602, True)
        definition(c, 5, 'warm_new_dependency', 602, False)
        # A changed selected dependency header introduces a new transitive
        # import. The closure is re-lexed and the new source bytes join its key.
        transitive = ('// inserted on disk\n' + dep_text).replace('module dep;\n', 'module dep;\nuse extra;\n').replace('pub fn answer()->i32{return 42;}', 'pub fn answer()->i32{return extra.amount();}')
        dep.write_text(transitive, encoding='utf-8')
        definition(c, 50, 'dependency_import_added', 603, True)
        definition(c, 51, 'warm_transitive', 603, False)
        extra.write_text(extra_text.replace('42', '43'), encoding='utf-8')
        definition(c, 52, 'transitive_dependency_edit', 603, True)
        definition(c, 53, 'warm_transitive_edit', 603, False)
        overlay = '// unsaved editor overlay\n// second line\n// third line\n' + dep_text
        c.notify('textDocument/didOpen', {'textDocument': {'uri': dep.as_uri(), 'languageId': 'vyx', 'version': 3, 'text': overlay}})
        assert c.diagnostics(dep.as_uri(), 3) == []
        definition(c, 6, 'unsaved_dependency_edit', 604, True)
        definition(c, 7, 'warm_unsaved_dependency', 604, False)
        c.notify('textDocument/didClose', {'textDocument': {'uri': dep.as_uri()}})
        assert c.diagnostics(dep.as_uri()) == []
        definition(c, 8, 'closed_overlay_restores_disk', 603, None)  # bounded slots may evict the old key
    finally:
        end_client(c)
    c = new_client(dict(env, VYX_LSP_DISABLE_SEMCACHE='1'))
    try:
        definition(c, 3, 'cache_disabled', 603, True)
    finally:
        end_client(c)
    assert dep.read_text(encoding='utf-8') == transitive
    assert extra.read_text(encoding='utf-8') == extra_text.replace('42', '43')
    assert consumer.read_text(encoding='utf-8') == use_text
    for label, elapsed, pids in samples:
        print(f'{label}: {elapsed * 1000:.1f} ms compiler_children={pids}')
    print('LSP semantic cache: exact coordinates across worker/restart/disk/overlay invalidation and unchanged user files passed')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--compiler', type=Path, required=True)
    p.add_argument('--clang')
    p.add_argument('--require-observation', action='store_true')
    a = p.parse_args()
    if a.require_observation and psutil is None:
        p.error('--require-observation requires psutil')
    env = os.environ.copy()
    env.pop('VYX_LSP_DISABLE_SEMCACHE', None)
    if a.clang:
        env['VYX_CLANG'] = a.clang
    with tempfile.TemporaryDirectory(prefix='vyx-lsp-semcache-') as tmp:
        verify(a.compiler.resolve(), Path(tmp), env, a.require_observation)