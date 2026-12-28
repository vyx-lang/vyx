"""Verify the three editor package formats and collect immutable local artifacts.

This does not build, install, sign or publish an extension. Run after the
individual host builds and tests, passing their actual package files.
"""
from __future__ import annotations
import argparse
import hashlib
import io
import json
import re
from pathlib import Path, PurePosixPath
import shutil
import stat
import xml.etree.ElementTree as ET
import zipfile


def validate_zip(z: zipfile.ZipFile) -> list[str]:
    names: set[str] = set()
    for item in z.infolist():
        name = item.filename
        path = PurePosixPath(name)
        assert name and not name.startswith(("/", "\\")) and "\\" not in name, name
        assert not any(part == ".." or ":" in part for part in path.parts), name
        # Archive extraction is never performed here, but reject ambiguous
        # package entries including case collisions on supported Windows hosts.
        key = str(path).casefold()
        assert key not in names, ("duplicate package path", name)
        names.add(key)
        assert not stat.S_ISLNK((item.external_attr >> 16) & 0xffff), ("symbolic link", name)
    assert z.testzip() is None, "archive CRC mismatch"
    files=[x.filename for x in z.infolist() if not x.is_dir()]
    for name in files:
        leaf=PurePosixPath(name).name.casefold()
        assert leaf not in {".env",".npmrc","credentials.json","id_rsa","id_ed25519"} and not leaf.endswith((".pfx",".p12",".key")),("sensitive archive file",name)
        if leaf.endswith((".json",".js",".xml",".md",".txt",".java",".cs",".ps1",".yml",".yaml",".toml",".svg")):
            data=z.read(name)
            # Pattern matches actual local profile paths or common private-key/
            # token formats, never prints the suspected secret.
            forbidden=(rb"(?i)[A-Z]:[\\/]Users[\\/][0-9]{5,}[\\/]",
                       rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
                       rb"gh[pousr]_[A-Za-z0-9_]{30,}",rb"github_pat_[A-Za-z0-9_]{40,}")
            assert not any(re.search(pattern,data) for pattern in forbidden),("possible private package content",name)
    return files


def listed(names, ending):
    found = [n for n in names if n == ending or n.endswith("/" + ending)]
    assert len(found) == 1, (ending, found)
    return found[0]


def vscode_info(z, names):
    doc = json.loads(z.read(listed(names,"extension/package.json")))
    assert doc["name"] == "vyx-language" and doc["publisher"] == "vyx-lang", doc["name"]
    languages = doc["contributes"]["languages"]
    vyx = next(x for x in languages if x["id"] == "vyx")
    assert set(vyx["extensions"]) >= {".vyx",".vyi"}
    assert any(x["type"] == "vyx" for x in doc["contributes"]["debuggers"])
    assert any(x["type"] == "vyx" for x in doc["contributes"]["taskDefinitions"])
    assert "extension/extension.js" in names
    commands={x["command"] for x in doc["contributes"]["commands"]}
    assert {"vyx.newProject","vyx.run","vyx.debugProject","vyx.installSdk","vyx.selectCompiler","vyx.selectAdapter"} <= commands
    assert "extension/sdk.js" in names
    assert any("command:vyx.newProject" in x["contents"] for x in doc["contributes"]["viewsWelcome"])
    if tuple(map(int,doc["version"].split("."))) >= (0,4,74):
        scopes = next(x["scopes"] for x in doc["contributes"]["semanticTokenScopes"] if x["language"]=="vyx")
        assert {"function","function.functionCall","struct","parameter","property","variable","variable.mutable","typeParameter"} <= scopes.keys()
        snippets = next(x["path"] for x in doc["contributes"]["snippets"] if x["language"]=="vyx")
        assert "extension/"+snippets.removeprefix("./") in names
    grammar = next(x["path"] for x in doc["contributes"]["grammars"] if x["language"]=="vyx")
    assert "extension/"+grammar.removeprefix("./") in names
    return {"id":doc["publisher"]+"."+doc["name"],"version":doc["version"],
            "engine":doc["engines"]["vscode"],"format":"VS Code VSIX"}


def local(tag):
    return tag.rsplit("}",1)[-1]


def first(root,title):
    return next(x for x in root.iter() if local(x.tag)==title)


def visualstudio_info(z,names):
    manifest=ET.fromstring(z.read(listed(names,"extension.vsixmanifest")))
    ident=first(manifest,"Identity").attrib
    assert ident["Id"]=="Vyx.VisualStudio", ident
    targets=[{"id":x.attrib["Id"], "range":x.attrib["Version"],
              "architecture":next((y.text for y in x if local(y.tag)=="ProductArchitecture"),None)}
             for x in manifest.iter() if local(x.tag)=="InstallationTarget"]
    assert {x["id"] for x in targets} >= {"Microsoft.VisualStudio.Community","Microsoft.VisualStudio.Pro","Microsoft.VisualStudio.Enterprise"} and all(x["architecture"]=="amd64" for x in targets),targets
    assets=[x.attrib for x in manifest.iter() if local(x.tag)=="Asset"]
    assert any(x["Type"]=="Microsoft.VisualStudio.MefComponent" and x["Path"] in names for x in assets),assets
    assert any(n.endswith(".tmLanguage.json") or n.endswith(".tmLanguage") for n in names)
    sdk_registry=listed(names,"Vyx.VisualStudio.pkgdef")
    sdk_bytes=z.read(sdk_registry)
    sdk_registration=sdk_bytes.decode("utf-16" if sdk_bytes.startswith((b"\xff\xfe",b"\xfe\xff")) else "utf-8-sig")
    assert "ToolsOptionsPages"+chr(92)+"Vyx"+chr(92)+"SDK" in sdk_registration and "CodeBase" in sdk_registration
    # Visual Studio must use the SDK-generated .vstman, not merely ship sample JSON.
    template_asset=next(x for x in assets if x["Type"]=="Microsoft.VisualStudio.ProjectTemplate")
    prefix=template_asset["Path"].replace(chr(92),"/").rstrip("/")+"/"
    registries=[n for n in names if n.startswith(prefix) and n.endswith(".vstman")]
    assert len(registries)==1,registries
    registry=ET.fromstring(z.read(registries[0]))
    ids=set()
    for container in registry:
        assert local(container.tag)=="VSTemplateContainer"
        folder=first(container,"RelativePathOnDisk").text.replace(chr(92),"/")
        template=ET.fromstring(z.read(prefix+folder+"/"+first(container,"TemplateFileName").text))
        ident_tag=first(template,"TemplateID").text
        assert ident_tag==first(container,"TemplateID").text
        ids.add(ident_tag)
        assert first(template,"LanguageTag").text=="Vyx"
        project=first(template,"Project")
        project_xml=ET.fromstring(z.read(prefix+folder+"/"+project.attrib["File"]))
        assert first(project_xml,"ConfigurationType").text=="Makefile"
        assert "vyx" in first(project_xml,"NMakeOutput").text
        assert "--manifest" in first(project_xml,"NMakeBuildCommandLine").text
        assert first(project_xml,"DebuggerFlavor").text=="WindowsLocalDebugger"
        assert first(project_xml,"LocalDebuggerCommand").text
        assert any("VyxCompiler.props" in x.attrib.get("Project","") for x in project_xml if local(x.tag)=="Import")
        assert prefix+folder+"/Vyx.toml" in names
    assert ids=={"Vyx.Project.Console","Vyx.Project.Library"},ids
    return {"id":ident["Id"],"version":ident["Version"],"targets":targets,"format":"Visual Studio VSIX"}


def jetbrains_info(z,names):
    manifests=[]
    for path in names:
        if not path.endswith(".jar"):continue
        with zipfile.ZipFile(io.BytesIO(z.read(path))) as jar:
            entries=validate_zip(jar)
            if "META-INF/plugin.xml" in entries:
                manifests.append((ET.fromstring(jar.read("META-INF/plugin.xml")),entries))
    plugins=[(x,entries) for x,entries in manifests if x.findtext("id")=="org.vyxlang.jetbrains"]
    assert len(plugins)==1, [x.findtext("id") for x,_ in manifests]
    root,entries=plugins[0];version=root.find("idea-version")
    assert version is not None and version.attrib.get("since-build"), "No IDE build range"
    ftypes=[x.attrib for x in root.iter("fileType")]
    assert any(set(x.get("extensions","").split(";"))>={"vyx","vyi"} for x in ftypes)
    dependencies=[{"id":x.text,**x.attrib} for x in root.findall("depends")]
    for dep in dependencies:
        if dep.get("config-file"):
            assert "META-INF/"+dep["config-file"] in entries,dep
    assert "org/vyxlang/jetbrains/VyxLspProvider.class" in entries
    assert "org/vyxlang/jetbrains/VyxSdkManager.class" in entries and "org/vyxlang/jetbrains/VyxSdkDialog.class" in entries
    generators=[x.get("implementation") for x in root.iter("directoryProjectGenerator")]
    assert len(generators)>=2, generators
    modern=[x.get("implementation") for x in root.iter("newProjectWizard.generator")]
    assert len(modern)>=2, modern
    configs=[x.get("implementation") for x in root.iter("configurationType")]
    assert "org.vyxlang.jetbrains.VyxRunType" in configs, configs
    assert any(x.get("id")=="Vyx.NewProject" for x in root.iter("action"))
    for class_name in generators+modern+configs:
        assert class_name.replace(".","/")+".class" in entries, class_name
    if tuple(map(int,root.findtext("version").split("."))) >= (0,4,74):
        assert any(x.get("implementation")=="org.vyxlang.jetbrains.VyxEditorSupport$Typed" for x in root.iter("typedHandler"))
        assert any(x.get("file")=="liveTemplates/Vyx.xml" for x in root.iter("defaultLiveTemplates"))
        assert {x.get("scheme") for x in root.iter("additionalTextAttributes")} >= {"Default","Darcula"}
        assert {"org/vyxlang/jetbrains/VyxSemanticColors.class","org/vyxlang/jetbrains/VyxHighlightLexer.class","liveTemplates/Vyx.xml","colors/VyxLight.xml","colors/VyxDark.xml"} <= set(entries)
    if any(x["id"]=="com.redhat.devtools.lsp4ij" for x in dependencies):
        assert "org/vyxlang/jetbrains/VyxDapFactory.class" in entries
        assert "org/vyxlang/jetbrains/VyxDebugRunner.class" in entries
    return {"id":root.findtext("id"),"version":root.findtext("version"),
            "ideBuild":version.attrib,"dependencies":dependencies,"platformModules":[x.attrib for x in root.findall("dependencies/module")],"format":"IntelliJ Platform ZIP"}


def collect(entries,out,allow_mixed=False):
    # Inspect every input before publishing any central package/manifest.
    planned=[]
    for family,source,read in entries:
        assert source.is_file(),source
        with zipfile.ZipFile(source) as z:
            names=validate_zip(z)
            info=read(z,names)
        checksum=hashlib.sha256(source.read_bytes()).hexdigest()
        target=out/("Vyx-"+family+"-"+info["version"]+source.suffix.lower())
        if target.exists():
            assert hashlib.sha256(target.read_bytes()).hexdigest()==checksum, target
        planned.append((family,source,target,info,checksum))
    assert allow_mixed or len({x[3]["version"] for x in planned})==1,"Package version mismatch; provide an explicit bundle label for a host-specific hotfix set"
    out.mkdir(parents=True,exist_ok=True)
    report=[]
    for family,source,target,info,checksum in planned:
        if source.resolve()!=target.resolve() and not target.exists():
            shutil.copyfile(source,target)
        assert hashlib.sha256(target.read_bytes()).hexdigest()==checksum
        (out/(target.name+".sha256")).write_text(checksum+"  "+target.name+"\n",encoding="ascii")
        report.append({"family":family,"file":target.name,"sizeBytes":target.stat().st_size,
                       "sha256":checksum,"origin":info})
        print(f"{family}: {target.name} {target.stat().st_size:,} bytes SHA256 {checksum}")
    (out/"manifest.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    # Read back the actual bytes as JSON and standard sha256sum records.
    assert json.loads((out/"manifest.json").read_text(encoding="utf-8"))==report
    for entry in report:
        sha=(out/(entry["file"]+".sha256")).read_text(encoding="ascii")
        assert sha.strip()==entry["sha256"]+"  "+entry["file"] and sha.endswith("\n")
    return report


def bundle(report,out,label=None):
    root=Path(__file__).resolve().parents[1]
    version=label or report[0]["origin"]["version"]
    name=f"Vyx-Editor-Extensions-{version}.zip"
    target=out/name
    docs=["README.md","vscode/README.md","vscode/TESTING.md",
          "visualstudio/README.md","jetbrains/README.md",
          "examples/hello-vyx/README.md","examples/hello-vyx/Vyx.toml",
          "examples/hello-vyx/src/main.vyx","examples/hello-vyx/src/math.vyx",
          "examples/hello-vyx/src/math_test.vyx","tools/verify_fixture.py","tools/sdk-distribution.md"]
    items=[(item,(root/item).read_bytes()) for item in docs]
    items.append(("artifacts/manifest.json",(out/"manifest.json").read_bytes()))
    if label:
        matrix={"bundleLabel":label,"packageVersions":{entry["family"]:entry["origin"]["version"] for entry in report}}
        items.append(("artifacts/bundle-version.json",(json.dumps(matrix,indent=2)+"\n").encode("utf-8")))
    for entry in report:
        filename=entry["file"]
        assert PurePosixPath(filename).name==filename, filename
        package=(out/filename).read_bytes()
        assert hashlib.sha256(package).hexdigest()==entry["sha256"]
        items.extend((("artifacts/"+filename,package),
                      ("artifacts/"+filename+".sha256",(out/(filename+".sha256")).read_bytes())))
    payload=io.BytesIO()
    with zipfile.ZipFile(payload,"w") as z:
        for item,data in items:
            info=zipfile.ZipInfo(item,date_time=(2020,1,1,0,0,0))
            info.compress_type=zipfile.ZIP_DEFLATED
            z.writestr(info,data)
    data=payload.getvalue()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert set(validate_zip(z))=={item for item,_ in items}
        assert json.loads(z.read("artifacts/manifest.json"))==report
        for entry in report:
            assert hashlib.sha256(z.read("artifacts/"+entry["file"])).hexdigest()==entry["sha256"]
            checksum=z.read("artifacts/"+entry["file"]+".sha256").decode("ascii")
            assert checksum.strip()==entry["sha256"]+"  "+entry["file"] and checksum.endswith("\n")
    digest=hashlib.sha256(data).hexdigest()
    if target.exists():assert hashlib.sha256(target.read_bytes()).hexdigest()==digest, target
    else:target.write_bytes(data)
    (out/(name+".sha256")).write_text(digest+"  "+name+"\n",encoding="ascii")
    print(f"bundle: {target.name} {target.stat().st_size:,} bytes, {len(items)} files, SHA256 {digest}")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--vscode",type=Path,required=True)
    p.add_argument("--visualstudio",type=Path,required=True,help="Visual Studio 2022 or shared VSIX")
    p.add_argument("--visualstudio2026",type=Path,help="Optional independently built Visual Studio 2026 VSIX")
    p.add_argument("--jetbrains",type=Path,required=True)
    p.add_argument("--output",type=Path,default=Path(__file__).resolve().parents[1]/"artifacts")
    p.add_argument("--bundle-label",help="Explicit local bundle label for independently versioned host hotfixes; each package retains its real manifest version.")
    a=p.parse_args()
    if a.bundle_label is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}",a.bundle_label):p.error("invalid bundle label")
    packages=[("vscode",a.vscode,vscode_info)]
    packages.append(("visualstudio-2022" if a.visualstudio2026 else "visualstudio",a.visualstudio,visualstudio_info))
    if a.visualstudio2026:packages.append(("visualstudio-2026",a.visualstudio2026,visualstudio_info))
    packages.append(("jetbrains",a.jetbrains,jetbrains_info))
    report=collect(packages,a.output,allow_mixed=a.bundle_label is not None)
    bundle(report,a.output,a.bundle_label)
