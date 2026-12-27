"""Validate the real packaged VS SDK template registry and generated VC projects.

No VSIX installation or IDE automation. MSBuild consumes the exact generated
vcxproj with the installed native C++ targets. Optionally LLDB validates the
generated Windows PDB and source breakpoint, not the Visual Studio GUI.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import uuid
import zipfile
import xml.etree.ElementTree as ET

T = "{http://schemas.microsoft.com/developer/vstemplate/2005}"
M = "{http://schemas.microsoft.com/developer/vstemplatemanifest/2015}"
V = "{http://schemas.microsoft.com/developer/vsx-schema/2011}"


def run(args, cwd, env, log):
    result = subprocess.run([str(a) for a in args], cwd=cwd, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=180, check=False)
    log.write_bytes(result.stdout)
    output = result.stdout.decode("utf-8", "replace")
    if result.returncode:
        raise RuntimeError(f"{args[0]} exit {result.returncode}: {output[-6000:]}")
    return output


def materialize(vsix: Path, out: Path):
    with zipfile.ZipFile(vsix) as z:
        names = z.namelist()
        assert z.testzip() is None
        extension = ET.fromstring(z.read("extension.vsixmanifest"))
        assert extension.find(f"{V}Metadata/{V}Identity").get("Version") == "0.4.73"
        assets = extension.findall(f"{V}Assets/{V}Asset")
        asset = next(a.get("Path") for a in assets if a.get("Type") == "Microsoft.VisualStudio.ProjectTemplate").replace("\\", "/")
        manifests = [n for n in names if n.startswith(asset + "/") and n.endswith(".vstman")]
        assert len(manifests) == 1, manifests
        reg = ET.fromstring(z.read(manifests[0]))
        assert reg.get("Locale") == "1033"
        containers = reg.findall(f"{M}VSTemplateContainer")
        assert len(containers) == 2
        kinds = set()
        for c in containers:
            assert c.get("TemplateType") == "Project"
            folder = asset + "/" + c.findtext(M + "RelativePathOnDisk").replace("\\", "/")
            template = ET.fromstring(z.read(folder + "/" + c.findtext(M + "TemplateFileName")))
            td = template.find(T + "TemplateData")
            assert td.findtext(T + "LanguageTag") == "Vyx"
            name = td.findtext(T + "TemplateID")
            assert name in {"Vyx.Project.Console", "Vyx.Project.Library"}
            assert c.findtext(f"{M}VSTemplateHeader/{T}TemplateData/{T}TemplateID") == name
            assert td.findtext(T + "ProjectType") == "VC"
            kind = name.rsplit(".", 1)[-1]
            kinds.add(kind)
            project = template.find(f"{T}TemplateContent/{T}Project")
            path = out / (kind + " Project With Spaces")
            path.mkdir()
            replacements = {"$safeprojectname$": "Demo_" + kind,
                            "$guid1$": str(uuid.uuid4()).upper()}
            def copy(source: str, dest: Path, replace: bool):
                assert not source.startswith("/") and ".." not in PurePosixPath(source).parts
                data = z.read(folder + "/" + source)
                if replace:
                    text = data.decode("utf-8")
                    for key, value in replacements.items():
                        text = text.replace(key, value)
                    data = text.encode("utf-8")
                dest.write_bytes(data)
            vcxproj = path / f"Demo_{kind}.vcxproj"
            copy(project.get("File"), vcxproj, project.get("ReplaceParameters") == "true")
            for item in project.findall(T + "ProjectItem"):
                copy(item.text, path / item.get("TargetFileName", item.text),
                     item.get("ReplaceParameters") == "true")
            assert (path / "Vyx.toml").is_file()
            yield kind, path, vcxproj
        assert kinds == {"Console", "Library"}


def exercise(vsroot, vsix, compiler, clang, cmake, lldb, out):
    env = os.environ.copy()
    localappdata=out / "isolated-localappdata"
    props_dir=localappdata / "Vyx" / "VisualStudio"
    props_dir.mkdir(parents=True)
    root=ET.Element("Project",xmlns="http://schemas.microsoft.com/developer/msbuild/2003")
    ET.SubElement(ET.SubElement(root,"PropertyGroup"),"VyxInstalledCompiler").text=str(compiler)
    ET.ElementTree(root).write(props_dir/"VyxCompiler.props",encoding="utf-8",xml_declaration=True)
    env.update(LOCALAPPDATA=str(localappdata), VYX_COMPILER=str(compiler), VYX_CLANG=str(clang),
               VSINSTALLDIR=str(vsroot) + "\\", PATH=str(clang.parent) + ";" + str(cmake.parent) + ";" + env.get("PATH", ""))
    msbuild = vsroot / "MSBuild/Current/Bin/MSBuild.exe"
    for kind, path, vcxproj in materialize(vsix, out):
        for cfg in ("Debug", "Release"):
            args = [msbuild, vcxproj, "/nologo", "/m:1", "/v:minimal",
                    "/p:Configuration=" + cfg, "/p:Platform=x64",
                    "/p:VyxExtraBuildArguments=-j 2"]
            overridden_env=dict(env,VYX_COMPILER=str(path/"missing-explicit-compiler.exe"))
            properties = run(args + ["-getProperty:VyxCompiler,ConfigurationType,NMakeOutput,LocalDebuggerCommand,LocalDebuggerWorkingDirectory,DebuggerFlavor,NMakeBuildCommandLine,NMakeReBuildCommandLine"],
                             path, overridden_env, out / f"{kind}-{cfg}-properties.log")
            props = json.loads(properties[properties.index("{"):])["Properties"]
            assert Path(props["VyxCompiler"]) == compiler, props
            assert props["ConfigurationType"] == "Makefile", props
            assert props["DebuggerFlavor"] == "WindowsLocalDebugger", props
            assert "--manifest" in props["NMakeBuildCommandLine"] and "--output-dir" in props["NMakeBuildCommandLine"]
            assert "-g" in props["NMakeBuildCommandLine"] if cfg == "Debug" else "-O2" in props["NMakeBuildCommandLine"]
            executable = Path(props["LocalDebuggerCommand"])
            assert executable == path / props["NMakeOutput"]
            assert Path(props["LocalDebuggerWorkingDirectory"]) == path
            run(args + ["/t:Build"], path, env, out / f"{kind}-{cfg}-build.log")
            assert executable.is_file() and executable.read_bytes()[:2] == b"MZ", executable
            result = run([executable], path, env, out / f"{kind}-{cfg}-run.log")
            if kind == "Console":
                assert "Hello from Vyx: 42" in result, result
            else:
                lib = path / f".vyx/vs-output/{cfg}/x86_64-pc-windows-msvc/lib/lib.lib"
                assert lib.is_file() and lib.read_bytes()[:8] == b"!<arch>\n", lib
            if cfg == "Debug":
                assert executable.with_suffix(".pdb").stat().st_size > 4096
                if lldb and kind == "Console":
                    output = run([lldb, "-b", "-o", "breakpoint set --file main.vyx --line 5",
                                  "-o", "run", "-o", "thread backtrace",
                                  "-o", "continue", "--", executable],
                                 path, env, out / f"{kind}-{cfg}-breakpoint.log")
                    assert "stop reason = breakpoint" in output and "main.vyx:5" in output, output
                    assert "Hello from Vyx: 42" in output and "exited with status = 0" in output, output
            print(f"{vsroot.name} {kind} {cfg}: MSBuild native project / build / startup executable verified", flush=True)
            if cfg == "Debug":
                run(args + ["/t:VyxCheck;VyxTest"], path, env, out / f"{kind}-check-test.log")
                run(args + ["/t:Clean"], path, env, out / f"{kind}-clean.log")
                assert not executable.exists(), executable
                run(args + ["/t:Rebuild"], path, env, out / f"{kind}-rebuild.log")
                assert executable.is_file()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for option in ("vsroot", "vsix", "compiler", "clang", "cmake", "output"):
        parser.add_argument("--" + option, required=True, type=Path)
    parser.add_argument("--lldb", type=Path)
    a = parser.parse_args()
    a.output.mkdir(parents=True, exist_ok=False)
    exercise(a.vsroot.resolve(), a.vsix.resolve(), a.compiler.resolve(), a.clang.resolve(), a.cmake.resolve(), a.lldb.resolve() if a.lldb else None, a.output.resolve())
    print(f"PASS: packaged SDK registry and both native project templates; logs {a.output}")
