"""Run packaged Vyx in a real Linux VS Code host on its own private Xvfb."""
import argparse, os, pathlib, shutil, subprocess, tempfile, zipfile, secrets, socket, struct, time
from pathlib import Path
here = Path(__file__).resolve().parent
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--code',type=Path,required=True);p.add_argument('--xvfb',type=Path,required=True)
p.add_argument('--vsix',type=Path,required=True);p.add_argument('--compiler',type=Path,required=True)
p.add_argument('--sync-only',action='store_true');p.add_argument('--output-parent',type=Path,required=True)
a=p.parse_args();a.output_parent.mkdir(exist_ok=True,parents=True)
root=Path(tempfile.mkdtemp(prefix='vyx-autoimport-',dir=a.output_parent));project=root/'project';project.mkdir()
(root/'ext').mkdir(); (root/'userdata/User').mkdir(parents=True); (root/'extensions').mkdir()
with zipfile.ZipFile(a.vsix) as zip:zip.extractall(root/'ext')
(project/'Vyx.toml').write_text('[project]\nname="smoke"\ndefault="app"\n[targets.app]\nkind="exe"\nsources=["main.vyx"]\n[targets.other]\nkind="exe"\nsources=["other.vyx"]\n',encoding='utf-8')
(project/'main.vyx').write_text('module smoke;\n\n\nfn main()->i32 { return 0; }\n',encoding='utf-8')
(project/'other.vyx').write_text('module other; fn main()->i32 { return 0; }\n',encoding='utf-8')
(project/'unrelated.toml').write_text('# unrelated TOML\n',encoding='utf-8')
(root/'userdata/User/settings.json').write_text('{"files.autoSave":"off","editor.quickSuggestions":true,"editor.suggest.showWords":false,"editor.inlineSuggest.enabled":false,"update.mode":"none","telemetry.telemetryLevel":"off","workbench.startupEditor":"none","extensions.autoCheckUpdates":false,"extensions.autoUpdate":false}',encoding='utf-8')
proxy=root/'trace-proxy';proxy.write_text((here/'trace_lsp_proxy.py').read_text(encoding='utf-8'),encoding='utf-8',newline='\n');proxy.chmod(0o700)
trace=root/'protocol.jsonl';env=dict(os.environ,VYX_COMPILER=str(proxy),VYX_HOST_REAL_COMPILER=str(a.compiler),VYX_HOST_TRACE=str(trace),XDG_CONFIG_HOME=str(root/'xdg-config'),XDG_CACHE_HOME=str(root/'xdg-cache'))
# WSLg mounts /tmp/.X11-unix read-only/nonsticky; use a private authenticated
# TCP display when the normal filesystem/abstract socket transport cannot work.
# It never changes the system X11 socket directory or user's display.
for display in range(95,150):
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as probe:probe.bind(('127.0.0.1',6000+display))
        break
    except OSError:continue
else:raise RuntimeError('No unused isolated X display port')
cookie=secrets.token_bytes(16);auth=root/'Xauthority'
fields=[b'',str(display).encode(),b'MIT-MAGIC-COOKIE-1',cookie]
with auth.open('wb') as f:
    f.write(struct.pack('!H',65535)) # FamilyWild: Xlib may canonicalize loopback as FamilyLocal
    for item in fields:f.write(struct.pack('!H',len(item))+item)
auth.chmod(0o600)
display_log=(root/'xvfb.log').open('wb')
xvfb=subprocess.Popen([str(a.xvfb),':'+str(display),'-screen','0','1280x720x24','-nolisten','unix','-nolisten','local','-listen','tcp','-auth',str(auth),'-noreset'],stdout=display_log,stderr=subprocess.STDOUT)
try:
    for _ in range(100):
        if xvfb.poll() is not None:raise RuntimeError('Xvfb stopped (see '+str(root/'xvfb.log')+')')
        try:
            with socket.create_connection(('127.0.0.1',6000+display),timeout=.1):break
        except OSError:time.sleep(.1)
    else:raise RuntimeError('Xvfb did not listen (see '+str(root/'xvfb.log')+')')
    env['DISPLAY']='127.0.0.1:'+str(display);env['XAUTHORITY']=str(auth)
    test=here/('manifest_sync.integration.js' if a.sync_only else 'autoimport.integration.js')
    cmd=[str(a.code),'--disable-gpu','--disable-software-rasterizer','--no-sandbox','--disable-workspace-trust','--skip-welcome','--skip-release-notes','--skip-add-to-recently-opened','--user-data-dir',str(root/'userdata'),'--extensions-dir',str(root/'extensions'),'--extensionDevelopmentPath='+str(root/'ext/extension'),'--extensionTestsPath='+str(test),str(project)]
    print('ISOLATED VS CODE AUTOIMPORT DIR:', root, flush=True)
    with (root/'host.log').open('wb') as log:
        result=subprocess.run(cmd,env=env,cwd=project,stdout=log,stderr=subprocess.STDOUT,timeout=130)
    print((root/'host.log').read_text(encoding='utf-8',errors='replace'))
    if result.returncode:raise SystemExit(result.returncode)
    expected='PASS manifest exact sync' if a.sync_only else 'PASS VSCode actual autoimport host test'
    if expected not in (root/'host.log').read_text(encoding='utf-8',errors='replace'):raise SystemExit('Missing real editor proof')
finally:
    if xvfb.poll() is None:xvfb.terminate();xvfb.wait(timeout=5)
    display_log.close()
