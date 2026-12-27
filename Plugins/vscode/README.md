# Vyx for VS Code

Desktop VS Code (1.85+) and compatible Node extension hosts. Tested host and version are recorded in TESTING.md. No compiler is bundled; use **Vyx: Install Official SDK** or install the matching native [Vyx SDK](https://github.com/vyx-lang/vyx/releases) version 0.4.71 or newer. Select **Vyx: Select Compiler** or set `vyx.compilerPath` to the SDK's actual vyxc executable. Alternatively set VYX_COMPILER or put vyxc on the extension host PATH. Remote SSH/WSL/container users must install the compiler on the remote host.

## Install / uninstall

```powershell
code --install-extension dist/vyx-language-0.4.72.vsix
code --uninstall-extension vyx-lang.vyx-language
```

Cursor, VSCodium and VS Code forks that support standard VSIX packages can use Extensions: Install from VSIX; their individual hosts have not all been verified. No web-only editor support. Restricted Mode does not invoke this extension.

Open a folder containing Vyx.toml, edit a .vyx or .vyi. TextMate syntax is local; diagnostics, completion, hover, definition, references, rename, formatting and project symbols use the real `vyxc lsp` protocol. Format Document uses the language server. Use Vyx: Restart Language Server if necessary; see Output → Vyx for errors.

## New project and one-click Run/Debug

Use **Vyx: New Project** from the Command Palette, Explorer's Vyx Project panel, or a folder's context menu. Select a parent folder, then Executable application or Static library, and enter a project name. The wizard creates a new subfolder with a valid Vyx.toml, source file and .gitignore; it never overwrites an existing directory. After creation choose a new VS Code window or add the project to the current multi-root workspace.

Click the Run/Debug icons in a Vyx editor or the Explorer Vyx Project panel. Run chooses the default executable target (or prompts when several exist); Debug builds the selected target with -g, reads the compiler's recorded artifact path, and launches native LLDB DAP without requiring launch.json. Set compiler/adapter preferences once; you can still use explicit launch.json for custom arguments or attach. Library-only projects support Build/Check, while Run/Debug clearly report that no executable target exists.

## Tasks

Run Vyx: Build/Check/Test/Run Project from the command palette. The current file's nearest parent Vyx.toml within the workspace is selected. Tasks: Run Task lists root-manifest project tasks; explicit nested projects can use:
```json
{"version":"2.0.0","tasks":[{"label":"Build Vyx (debug)","type":"vyx","command":"build","debug":true,"target":"app","group":"build","problemMatcher":["$vyx"]}]}
```
Optional task definition keys: manifest (relative to workspace or absolute), target, args (CLI argument array), debug (build/run only), compilerPath (optional explicit compiler override). vyx.jobs controls process workers. Tasks execute native programs directly, without shell interpolation.

## Native debugger

Build an executable with `vyxc build -g` or `vyxc source.vyx -g --emit=exe -o app.exe`. Ensure LLDB DAP or an actual GDB DAP backend is installed. Debugger backend and optional executable path are configured via vyx.debugger.backend and vyx.debugger.adapterPath. Debug Adapter Protocol is carried by `vyxc dap --debugger <backend> --adapter <path>`, not simulated. Set the actual built executable in launch.json (paths differ by platform and project).
```json
{"version":"0.2.0","configurations":[{"type":"vyx","request":"launch","name":"Debug Vyx","program":"${workspaceFolder}/app.exe","cwd":"${workspaceFolder}","args":[],"stopOnEntry":true},{"type":"vyx","request":"attach","name":"Attach Vyx","pid":12345}]}
```
Replace the illustrative PID with the real target. Native debugger capabilities and supported launch fields depend on the selected backend. A launch-specific compilerPath selects the same SDK for metadata, automatic debug build and the DAP adapter; otherwise the project workspace compiler is used. Launch env accepts a JSON object of environment names and string values for the debuggee (e.g. {"MODE":"debug"}) or NAME=VALUE strings. The extension converts these to native LLDB array/GDB object form. LLDB DAP is the recommended default. The Ubuntu GDB 15 development build accepts native DAP connections but returned notStopped during VS Code's asynchronous startup; use LLDB for the verified editor workflow on that host. GDB stopOnEntry is translated to stopAtBeginningOfMainSubprogram. On the official Windows SDK, the extension starts the adjacent native compiler for protocol sessions with the same SDK environment, so terminating a protocol process also reaches its native cleanup. Source-level stepping requires matching -g debug symbols. For debugger failures run `vyxc dap --debugger lldb --probe`, and set the adapter path if necessary.

## Build

```powershell
npm ci
npm test
npm run package
```
The real editor integration source is test/host.integration.js, runnable with VS Code's --extensionDevelopmentPath and --extensionTestsPath using a disposable project copy and VYX_COMPILER set; VYX_HOST_TEST_DAP=1 and VYX_HOST_LLDB=/path/to/lldb-dap also exercise the native debugger. Standard VS Code API implementation follows the [LSP guide](https://code.visualstudio.com/api/language-extensions/language-server-extension-guide), [DAP guide](https://code.visualstudio.com/api/extension-guides/debugger-extension) and [Task Provider guide](https://code.visualstudio.com/api/extension-guides/task-provider).

## SDK installation (extension 0.4.73)

If no compiler can be resolved, Vyx opens a native setup picker: Download official Latest, Choose release version, Browse local compiler, or Cancel. The same picker is available from the Explorer Vyx Project view and Command Palette. A separate confirmation identifies the exact release and package before download. GitHub's public API is used without tokens; if it is rate limited for Latest, Vyx validates the official GitHub latest-tag redirect and downloads the exact platform asset using official size and checksum sidecar, explicitly reporting that an API digest is unavailable. Historical release listing requires the public API; a failure offers manual compiler browsing or official release links. No silent download, prerequisites installation, PATH change, or installer-code execution. After verified extraction into unique extension-managed SDK storage, you may separately choose to use the installed compiler. This starts normal language tooling. Windows/Linux x64 and macOS Intel/ARM64 official tar.gz assets are supported; unsupported hosts must provide their own compiler.

The downloader verifies the official .sha256 companion and API digests when present, package size and native binary architecture/version. It rejects unsafe archive paths, links, special files, non-tar formats, and over-limit archives; no shell extraction. Download and extraction progress are cancellable; a failed or cancelled new installation leaves the existing SDK untouched. External host C/C++ toolchain, CMake/Ninja and debugger remain separately installed prerequisites.

**Vyx: Choose Project Debug Settings** uses native VS Code project/manifest and target pickers, executable/working-directory file dialogs, validated JSON argument/environment inputs and debugger backend picker. Or use standard launch.json via native Run and Debug. **Vyx: Select Native Debug Adapter** browses for installed lldb-dap/GDB.
