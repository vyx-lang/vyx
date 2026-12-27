# Verification (2026-12-27)

- Official Windows x64 Vyx SDK 0.4.71, commit 90d8b15b95cdad56c08bdb26034ab5b6a220b87d; Node 24.17.0; installed VS Code 1.151.1 x64.
- npm test with VYX_TEST_COMPILER set: five tests passed, including actual TextMate Oniguruma tokenization and real Content-Length JSON-RPC to the SDK native language server. Verified diagnostics after open/change, completion, hover, definition, references, prepareRename/rename, formatting and document symbols.
- Extension-generated native task argv (check, build, test, run) exercised on an isolated copy of hello-vyx. All exit 0; test 1 passed; run printed Vyx editor project: 45.
- Repository native DAP suite using the extension's SDK native executable/environment and LLDB DAP 22.1.8: actual source breakpoints, threads, stack, variable/record fields, evaluate, stepping, conditional breakpoint, continue/exit, attach/detach, and abrupt adapter process cleanup passed.
- Windows SDK wrapper vyxc.exe waits for its real child; directly killing the wrapper in the abrupt-exit regression left a transient debuggee. Extension protocolLaunch now selects its adjacent vyxc-native.exe for official Windows SDK layouts and mirrors the launcher environment. The full native DAP suite then passed, including cancellation cleanup.
- VSIX created using official vsce, installed/listed/uninstalled using actual VS Code CLI with isolated --user-data-dir and --extensions-dir. No globally installed extension or user project file changed.
- Real official Linux VS Code 1.151.1 extension host ran on isolated WSL Xvfb (two CPU cores, GPU disabled, no visible desktop or global install) using verified Linux SDK 0.4.71. Initial run caught the vscode-languageclient executable stdio transport appending unsupported --stdio; the extension now omits explicit transport, using the library's default stdio without extra flags. Actual extension activation, language registration, editor definition/hover/completion/references/rename/diagnostics/change/format, unchanged disk source, real task provider and check exit 0 passed.
- Real VS Code debug.startDebugging with privately extracted official Ubuntu LLDB 18.1.3 and verified Linux Vyx SDK: initialize/launch/source breakpoint registration/configurationDone, entry stop, native threads and stack, continue to actual Vyx source line 3, scopes/evaluate n=40, continue to process exit 42 and disconnect all passed. Full editor host test finished exit 0.
- Actual VS Code GDB 15 DAP descriptor reached initialize/launch/source breakpoint registration, but the native debugger rejected concurrent configurationDone with notStopped; old GDB editor sessions are not certified. Use LLDB as default. Windows extension-host GUI and other VS Code-compatible forks remain unverified; Windows native protocol and isolated VSIX install/uninstall are independently verified.

To run repeatable automated tests:
```powershell
$env:VYX_TEST_COMPILER = "C:/path/to/vyxc.exe"
npm ci
npm test
npm run package
```

## Extension 0.4.72 project wizard and automatic Run/Debug

Real Linux VS Code 1.151.1 isolated Xvfb with two workspace roots and official Vyx SDK 0.4.71: extension command created executable and static library templates in the second workspace root; a duplicate creation was refused without altering source. Real VS Code task provider built and checked the library, ran the executable (exit 0). Automatic Debug Project used a real -g build, compiler artifact-file result, LLDB18 DAP, source breakpoint at generated main.vyx line 4, threads/stack, continue and exit 0; no launch.json was created. Full extension host test exited 0. Reproducible editor test source: test/wizard.integration.js; pass it via --extensionTestsPath with a disposable two-root .code-workspace and set VYX_COMPILER and VYX_HOST_LLDB. Interactive dialog screens were not clicked; identical command implementation was invoked using its programmatic options.

Final 0.4.72 consistency regression: Windows npm test 8/8. In the real Linux VS Code host a launch-specific compiler executable wrapper recorded exactly metadata, build, dap (each execs the official SDK), proving the selected compiler is consistent. A real LLDB 18 debuggee had VYX_DEBUG_PROBE=project-env-probe in its own /proc/PID/environ at the source breakpoint, then exited 0. The LLDB native array form is required by LLVM 18; both name/value object and NAME=VALUE array input are accepted by the extension. GDB environment conversion has unit coverage; its older IDE launch issue remains as noted above. Full host test completed exit 0.

## Extension 0.4.73 SDK and native setup

Windows SDK tests cover actual Windows/Linux official archives, strictly checked SHA-256 and sidecar digest, safe tar extraction, executable architecture and wrong-host rejection. Adversarial tests exercise traversal, absolute/Windows path forms, link/special file records, malformed ZIP, case collisions/duplicate files, over-limit archives, invalid redirects/checksums, bad payload hash and cancellation. Actual public GitHub download of Linux SDK with API digest and Windows SDK using the anonymously rate-limited Latest fallback passed SHA-256 and native binary checks in isolated directories. Source fixture hashes correspond to the official verified 0.4.71 release build-90d8b15b95cdad56c08bdb26034ab5b6a220b87d. No downloaded compiler was executed by the installer.

Real isolated Linux VS Code 1.151.1 extension host opened the SDK setup native picker and cancelled it without installing, then passed all prior project creation, task, explicit SDK, DAP, native environment and source breakpoint tests; exit 0. Native dialog selections themselves were not clicked; the setup cancellation was invoked in VS Code through its command API. No desktop-global installs.

Additional official Windows and both macOS SDK assets were downloaded directly over HTTPS: Windows x64 (anonymous Latest fallback), macOS x64 and ARM64 (official API metadata fixture with digest). All four official platform tar archives passed byte-count/SHA-256, bounded extraction and PE/ELF/Mach-O architecture checks. macOS binaries were not executed and no macOS IDE host tested. Windows isolated VS Code CLI upgraded the installed 0.4.72 extension to 0.4.73, listed the new version, then removed it. Final Windows npm suite: 13/13 passed.
