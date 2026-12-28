"""Optional real IDE process smoke using an isolated config/system/plugins/log directory."""
import argparse,json,os,re,shutil,subprocess,tempfile,zipfile
from pathlib import Path

HERE=Path(__file__).resolve().parent
p=argparse.ArgumentParser(description=__doc__)
p.add_argument("--ide",type=Path,required=True)
p.add_argument("--lsp4ij",type=Path)
p.add_argument("--compiler",type=Path)
p.add_argument("--zip",type=Path,default=HERE/"build/vyx-jetbrains-0.4.74.zip")
a=p.parse_args()
root=Path(tempfile.mkdtemp(prefix="headless-",dir=HERE/"build"))
for name in ("config","system","plugins","logs","appdata","localappdata","temp","project","results"):
    (root/name).mkdir()
with zipfile.ZipFile(a.zip) as z:z.extractall(root/"plugins")
if a.lsp4ij:shutil.copytree(a.lsp4ij,root/"plugins/lsp4ij")
project=root/"project";(project/"main.vyx").write_text("module smoke;\nstruct Point { x: i32 }\nfn add(value: i32)->i32 { var total = value; return total; }\nfn main()->i32 { let p = Point { x: 1 }; return add(p.x); }\n",encoding="utf-8")
if os.environ.get("VYX_EDITOR_PROTOCOL")=="lsp4ij":
    (project/".idea").mkdir()
    (project/".idea/workspace.xml").write_text('<project version="4"><component name="VyxWorkspaceSettings"><option name="useLsp4ij" value="true"/></component></project>')
(project/"Vyx.toml").write_text("[project]\nname=\"smoke\"\ndefault=\"main\"\n[targets.main]\nsources=[\"main.vyx\"]\n")
# A separate throwaway inspection verifies the actual PSI language and
# platform highlighter factory after the production ZIP is installed.
classes=root/"probe-classes";classes.mkdir()
java_home=a.ide/"jbr"
if not (java_home/"bin").is_dir():java_home=java_home/"Contents/Home"
javac=java_home/"bin"/("javac.exe" if os.name=="nt" else "javac")
src=HERE/"src/headless/java/org/vyxlang/probe/VyxSmokeInspection.java"
subprocess.run([str(javac),"-J-XX:ActiveProcessorCount=2","--release","21","-classpath",str(a.ide/"lib/*"),"-d",str(classes),str(src),str(src.with_name("VyxLspTestActivity.java"))],check=True)
probe=root/"plugins/vyx-probe/lib";probe.mkdir(parents=True)
with zipfile.ZipFile(probe/"vyx-probe.jar","w",zipfile.ZIP_DEFLATED) as jar:
    jar.writestr("META-INF/plugin.xml",'<idea-plugin><id>org.vyxlang.probe</id><name>Vyx headless test only</name><version>1</version><vendor>Vyx test</vendor><depends>com.intellij.modules.platform</depends><depends>com.intellij.modules.lsp</depends><extensions defaultExtensionNs="com.intellij"><postStartupActivity implementation="org.vyxlang.probe.VyxLspTestActivity"/><localInspection language="Vyx" implementationClass="org.vyxlang.probe.VyxSmokeInspection" shortName="VyxSmoke" displayName="Vyx Smoke" groupName="Vyx" enabledByDefault="true" level="WARNING"/></extensions></idea-plugin>')
    for file in classes.rglob("*.class"):jar.write(file,file.relative_to(classes))
profile=root/"profile.xml";profile.write_text('<profile version="1.0"><option name="myName" value="Vyx Probe"/><inspection_tool class="VyxSmoke" enabled="true" level="WARNING" enabled_by_default="true"/></profile>')
properties=root/"idea.properties"
properties.write_text("".join(f"idea.{n}.path={(root/folder).as_posix()}\n" for n,folder in (("config","config"),("system","system"),("plugins","plugins"),("log","logs"))))
vm=root/"custom.vmoptions";vm.write_text(f"-XX:ErrorFile={(root / 'jvm_error_%p.log').as_posix()}\n-XX:HeapDumpPath={(root / 'heap.hprof').as_posix()}\n-Xmx1400m\n-XX:ActiveProcessorCount=2\n-Djava.awt.headless=true\n-Didea.headless.enable=true\n-Dide.browser.jcef.enabled=false\n-Didea.initially.ask.config=never\n-Didea.skip.setup=true\n")
env=dict(os.environ,IDEA_PROPERTIES=str(properties),IDEA_VM_OPTIONS=str(vm),IDEA_JDK=str(a.ide/"jbr"),APPDATA=str(root/"appdata"),LOCALAPPDATA=str(root/"localappdata"),TEMP=str(root/"temp"),TMP=str(root/"temp"))
if "clion" in a.ide.name.lower():env.update(CLION_PROPERTIES=str(properties),CLION_VM_OPTIONS=str(vm),CLION_JDK=str(a.ide/"jbr"))
if a.compiler:env["VYX_COMPILER"]=str(a.compiler.resolve())
if os.name=="nt":
    exe=a.ide/"bin/inspect.bat"
    command=[str(exe),str(project),str(profile),str(root/"results"),"-v2"]
else:
    command=[str(a.ide/"bin/inspect.sh"),str(project),str(profile),str(root/"results"),"-v2"]
print("ISOLATED HEADLESS DIR:",root,flush=True)
with (root/"launcher.log").open("wb") as log:
    proc=subprocess.Popen(command,env=env,stdout=log,stderr=subprocess.STDOUT,cwd=project)
    try:exit_code=proc.wait(timeout=120)
    except subprocess.TimeoutExpired:
        if os.name=="nt":subprocess.run(["taskkill","/PID",str(proc.pid),"/T","/F"],capture_output=True)
        else:proc.kill()
        proc.wait();exit_code="timeout"
logs=[root/"launcher.log",*(root/"logs").glob("idea.log")]
for path in logs:
    data=path.read_text(encoding="utf-8",errors="replace")
    print(path.name,"(bytes",len(data),")",flush=True)
    for line in data.splitlines():
        if any(word in line.lower() for word in ("vyx language","org.vyxlang.jetbrains","license","headless","plugin exception","cannot load","incompatible","loaded custom plugins")):print(line[:600])
print("exit",exit_code)
launcher=(root/"launcher.log").read_text(encoding="utf-8",errors="replace")
combined="\n".join(f.read_text(encoding="utf-8",errors="replace") for f in logs)
if exit_code!=0 or "Vyx Language (org.vyxlang.jetbrains, 0.4.74)" not in combined or "Analyzing code in " not in launcher or "main.vyx" not in launcher or "VYX_EDITOR_COLOR PASS" not in combined or "VYX_EDITOR_TYPED_BRACES PASS" not in combined or "VYX_EDITOR_LIVE_TEMPLATES PASS" not in combined or "VYX_EDITOR_LSP_MAPPING PASS" not in combined or "VYX_FORM PASS" not in combined or "VYX_EXISTING_PROJECT PASS" not in combined or "VYX_MODERN_WIZARD PASS" not in combined or "VYX_RUN_CONFIG PASS" not in combined or "VYX_DAP_CONFIG PASS" not in combined or "VYX_WIZARD_REGISTRY PASS" not in combined or "VYX_SMOKE language=Vyx fileType=Vyx highlighter=org.vyxlang.jetbrains.VyxHighlighterFactory" not in combined:
    raise SystemExit("Headless plugin activation/inspection did not pass; see isolated logs.")
if os.environ.get("VYX_EDITOR_PROTOCOL") and "VYX_EDITOR_PROTOCOL PASS" not in combined:raise SystemExit("Native LSP semantic/completion protocol did not pass.")
if os.environ.get("VYX_TEST_LIVE_SDK")=="1" and "VYX_LIVE_SDK PASS" not in combined:raise SystemExit("Live SDK transport through actual IDE did not pass.")
print("Actual IDE loaded Vyx plugin and inspected .vyx source PASS")
