import argparse,os,shutil,subprocess,tempfile,zipfile
from pathlib import Path
HERE=Path(__file__).resolve().parent
p=argparse.ArgumentParser()
p.add_argument('--ide',type=Path,required=True);p.add_argument('--compiler',type=Path,required=True);p.add_argument('--new-compiler',type=Path);p.add_argument('--optional',action='store_true');p.add_argument('--require-end-tabstop',action='store_true');p.add_argument('--lsp4ij',type=Path);p.add_argument('--zip',type=Path,default=HERE/'build/vyx-jetbrains-0.4.74.zip')
a=p.parse_args()
root=Path(tempfile.mkdtemp(prefix='autopopup-',dir=HERE/'build'))
for n in ('config','system','plugins','logs','appdata','localappdata','temp','project','classes'):(root/n).mkdir()
with zipfile.ZipFile(a.zip) as z:z.extractall(root/'plugins')
if a.lsp4ij:shutil.copytree(a.lsp4ij,root/'plugins/lsp4ij')
project=root/'project'
(project/'main.vyx').write_text('module smoke;\nstruct MyStruct { field1: i32, field2: f64 }\nfn main()->i32 {\n    let a=\n    return 0;\n}\n',encoding='utf-8')
if a.optional:
    (project/".idea").mkdir()
    (project/".idea/workspace.xml").write_text('<project version="4"><component name="VyxWorkspaceSettings"><option name="useLsp4ij" value="true"/></component></project>')
(project/'Vyx.toml').write_text('[project]\nname="smoke"\ndefault="main"\n[targets.main]\nsources=["main.vyx"]\n')
classes=root/'classes'
subprocess.run([str(a.ide/'jbr/bin/javac.exe'),'-J-XX:ActiveProcessorCount=2','--release','21','-classpath',str(a.ide/'lib/*'),'-d',str(classes),str(HERE/'src/headless/java/org/vyxlang/probe/VyxPopupStarter.java'),str(HERE/'src/headless/java/org/vyxlang/probe/VyxPopupConfigurator.java'),str(HERE/'src/headless/java/org/vyxlang/probe/VyxPopupGlobalInspection.java')],check=True)
probe=root/'plugins/popup-probe/lib';probe.mkdir(parents=True)
with zipfile.ZipFile(probe/'popup-probe.jar','w',zipfile.ZIP_DEFLATED) as jar:
    jar.writestr('META-INF/plugin.xml','<idea-plugin><id>org.vyxlang.popup.probe</id><name>Vyx autopopup test only</name><version>1</version><vendor>Vyx test</vendor><depends>com.intellij.modules.platform</depends><depends>com.intellij.modules.lsp</depends><extensions defaultExtensionNs="com.intellij"><commandLineInspectionProjectConfigurator implementation="org.vyxlang.probe.VyxPopupConfigurator"/><globalInspection implementationClass="org.vyxlang.probe.VyxPopupGlobalInspection" shortName="VyxPopup" displayName="Vyx Popup" groupName="Vyx" enabledByDefault="true" level="WARNING"/></extensions></idea-plugin>')
    for f in classes.rglob('*.class'):jar.write(f,f.relative_to(classes))
properties=root/'idea.properties';properties.write_text(''.join(f'idea.{n}.path={(root/folder).as_posix()}\n' for n,folder in (('config','config'),('system','system'),('plugins','plugins'),('log','logs'))))
vm=root/'custom.vmoptions';vm.write_text('-Xmx1400m\n-XX:ActiveProcessorCount=2\n-Djava.awt.headless=true\n-Didea.headless.enable=true\n-Dide.browser.jcef.enabled=false\n-Didea.initially.ask.config=never\n-Didea.skip.setup=true\n')
env=dict(os.environ,CLION_PROPERTIES=str(properties),CLION_VM_OPTIONS=str(vm),CLION_JDK=str(a.ide/'jbr'),APPDATA=str(root/'appdata'),LOCALAPPDATA=str(root/'localappdata'),TEMP=str(root/'temp'),TMP=str(root/'temp'),VYX_COMPILER=str(a.compiler.resolve()))
profile=root/"profile.xml";profile.write_text('<profile version="1.0"><option name="myName" value="Popup Probe"/><inspection_tool class="VyxPopup" enabled="true" level="WARNING" enabled_by_default="true"/></profile>')
(root/"results").mkdir()
if a.new_compiler:env["VYX_POPUP_NEW_COMPILER"]=str(a.new_compiler.resolve())
if a.optional:env["VYX_POPUP_OPTIONAL"]="1"
if a.require_end_tabstop:env["VYX_POPUP_REQUIRE_END_TABSTOP"]="1"
print('ISOLATED POPUP DIR:',root,flush=True)
with (root/'launcher.log').open('wb') as log:
    proc=subprocess.Popen([str(a.ide/'bin/inspect.bat'),str(project),str(profile),str(root/"results"),"-v2"],env=env,stdout=log,stderr=subprocess.STDOUT,cwd=project)
    try:exit_code=proc.wait(timeout=105)
    except subprocess.TimeoutExpired:
        subprocess.run(['taskkill','/PID',str(proc.pid),'/T','/F'],capture_output=True);proc.wait();exit_code='timeout'
print((root/'launcher.log').read_text(encoding='utf-8',errors='replace'))
print('exit',exit_code)
if exit_code!=0 or 'VYX_REAL_AUTOPOPUP PASS' not in (root/'launcher.log').read_text(encoding='utf-8',errors='replace'):raise SystemExit('Actual typed action probe failed')
