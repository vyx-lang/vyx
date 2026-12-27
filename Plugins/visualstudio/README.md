# Vyx Language Support for Visual Studio (Windows)

Native MEF ILanguageClient and TextMate editor extension, not VS Code. Extension version 0.4.73. Targets Visual Studio 2022 version 17.14+ and Visual Studio 2026 version 18.9+ (separate x64 packages, built against the actual installed SDKs). Install an SDK (0.4.71 or newer) using **Tools > Options > Vyx > SDK**, Browse to a local compiler, or use the optional official GitHub installer. VYX_COMPILER, VYX_HOME/bin/vyxc.exe and absolute PATH entries remain alternatives. Missing paths prompt a choice rather than silently downloading; no workspace executable is auto-trusted.

The native VS LSP client handles framing over raw Win32 binary stdio without the .NET Framework StreamWriter BOM trap. The extension launches the actual SDK native process, with inherited environment overrides retained. It exposes host-supported diagnostics, completion, hover, definition, references, rename and formatting. TextMate also covers .vyi. Function availability depends on actual VS host support.

## Vyx SDK installer / compiler selection

**Tools > Options > Vyx > SDK** is a real registered native VS options page. Browse uses the native Windows file dialog with an existing executable filter and validates the selected absolute Windows x64 PE file. If the language server cannot locate a compiler, an owned native dialog offers Browse, Download Latest, Choose Version, or Cancel. No network request is made automatically.

Download controls query the official https://api.github.com/repos/vyx-lang/vyx/releases endpoint; if the anonymous Latest API is unavailable, the installer may resolve only a strict same-repository https://github.com/vyx-lang/vyx/releases/latest redirect and look up the exact official asset and checksum. A version list requires the API. Unsupported host architectures are reported rather than substituting x64. Visual Studio package itself is native Windows x64. GitHub's official sidecar SHA-256 always must match the archive; if the API provides digest values for both assets, both must also match. The archive is streamed within bounded size, validated before extraction, and only safe regular files and directories in the expected TAR.GZ are extracted into an isolated scratch directory. No links, special entries, path traversal, ADS, duplicates or mismatched PE architectures are allowed. A second explicit confirmation is required before local installation. The generated SDK has a unique immutable directory under local per-user Vyx VisualStudio SDKs; the installer doesn't run downloaded binaries or change system PATH. A final choice controls whether to select the installed compiler.

Selected compiler is saved to the Vyx per-user MSBuild property sheet and picked up by new Vyx VC projects and LSP without a PATH change. Existing Open Folder task configurations may use process-local VYX_COMPILER when not explicitly set; older externally created projects may still need their own explicit compiler selection. Save by Apply/OK; restart VS or reopen your Vyx solution if a language server/build node already has the former compiler loaded.

## Create, build, run and debug in the actual Visual Studio project wizard

Extension version 0.4.73 adds two native Microsoft project templates, published as the VSIX `Microsoft.VisualStudio.ProjectTemplate` asset. The installed VSSDK generates the template registry (.vstman). Use **File > New > Project** and search for **Vyx** (language tag Vyx):
- **Vyx Console Application**: a real Vyx.toml with an executable plus a test target.
- **Vyx Static Library**: a reusable static library plus a real dependent test executable.

The templates generate a normal .vcxproj, Vyx manifest, sources and project-local ignore rules. They use the built-in Visual C++ Makefile project system, not a fake compiler: MSBuild invokes the actual vyxc SDK, independently exports Debug and Release artifacts, and knows the exact executable. No hand-editing launch.vs.json, tasks.vs.json, or manual binary selection is needed for new projects. Visual Studio must have its Visual C++ project system and desktop C++ build/debug components installed.

- Build: Ctrl+Shift+B. Debug: F5. Run without debugger: Ctrl+F5. In a library project, F5/Ctrl+F5 launches its test executable.
- Debug generates source-level Windows PDB and uses `WindowsLocalDebugger`, the Visual Studio native debugger. Release uses optimization level 2. The generated Debugging property page provides executable, working directory, arguments and environment. Before running, normal VS build scheduling invokes vyxc. NMake properties show/edit the real compiler command. Override compiler location via `VYX_COMPILER`, `VYX_HOME`, PATH, or the project MSBuild property `VyxCompiler`; add optional compiler flags via `VyxExtraBuildArguments`. The projects use the x86_64 Windows MSVC ABI on this native VS bridge. The SDK selected on the Vyx options page is imported by new native project files; a project-level VyxCompiler property can still override it.
- The projects also expose native MSBuild targets `VyxCheck` and `VyxTest` (for example `msbuild MyProject.vcxproj /t:VyxTest`).
- Existing Open Folder projects can still use the optional templates/tasks.vs.json and launch.vs.json as before. A native VS solution created from these templates gets the automatic startup configuration; arbitrary Open Folder projects do not yet auto-create a native solution. Do not overwrite an existing local task/launch file.

Visual Studio's public generic LSP extension API does not expose portable DAP registration. There is no claim of Vyx DAP in VS IDE; the native C++ project bridge uses actual PDB and VS native debugger. For the Vyx DAP path use VS Code or the companion JetBrains plugin.

Build: run build.ps1 with -VsRoot pointing at a VS installation with VS SDK and .NET Framework 4.8 developer pack; -VsVersion 17.0 or 18.0. Generates VSIX under bin/VS17.0/Release or bin/VS18.0/Release without deployment. Install manually using VSIX Installer; uninstall via Extensions > Manage Extensions > Installed > Vyx Language Support. Restart Visual Studio when prompted.

Official SDK documentation:
- https://learn.microsoft.com/visualstudio/extensibility/getting-started-with-the-vsix-project-template
- https://learn.microsoft.com/visualstudio/extensibility/visual-studio-template-manifest-schema-reference
- https://learn.microsoft.com/visualstudio/ide/template-tags
- https://learn.microsoft.com/cpp/build/reference/creating-a-makefile-project
- https://learn.microsoft.com/visualstudio/extensibility/adding-an-lsp-extension
- https://learn.microsoft.com/visualstudio/extensibility/language-configuration
- https://learn.microsoft.com/visualstudio/ide/customize-build-and-debug-tasks-in-visual-studio

Headless verification: tests/test_project_templates.py reads the actual packaged SDK-generated registry and materializes each template, validates real MSBuild project evaluation and invokes the installed Visual C++ targets for build/run/check/test/clean/rebuild. Optional LLDB verifies a native Vyx source breakpoint from the generated PDB. This does not simulate or claim a click through the Visual Studio GUI. tests/run.ps1 invokes the repository LSP tests through the compiled extension ILanguageClient and Microsoft SDK Connection, using the official Vyx compiler. No global IDE install occurs. GUI and host-specific commands must still be validated manually.

Trace: set vyx.trace.server to Messages in .vs/VSWorkspaceSettings.json when diagnosing host integration; default Off.
