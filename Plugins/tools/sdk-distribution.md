# Official Vyx SDK distribution contract

The extensions do not embed or execute a compiler as part of installation. The installed compiler is used only after the user chooses it and requests normal language/build/debug features.

| Host operating system | Host architecture | Exact official asset |
|---|---|---|
| Windows | x64 | vyxc-windows-x86_64.tar.gz |
| Linux | x64 | vyxc-linux-x86_64.tar.gz |
| macOS | x64 | vyxc-macos-x86_64.tar.gz |
| macOS | arm64 | vyxc-macos-arm64.tar.gz |

An unsupported architecture must report absent matching assets and allow browsing a local compiler. The Visual Studio packages themselves target Windows x64. Never substitute another operating system or CPU asset.

The release is looked up dynamically from the official GitHub repository vyx-lang/vyx. Use the official Latest release API or release list, reject drafts/prereleases, and require the exact archive and its .sha256 companion. When the anonymous Latest API is unavailable, an official same-repository HTTPS Latest redirect may be followed to a strictly validated release tag, then the exact asset and checksum URLs checked for positive bounded sizes. This fallback verifies the published SHA-256 sidecar alone; when the API supplies asset digests, verify both the archive and sidecar digests as well. Never use user Git credentials, hard-code a current release as Latest, or redirect to a foreign repository. Network failure must offer retry or local compiler selection.

Install only after an explicit user selection and confirmation. Keep progress/cancellation, stream bounded download, validate hashes/size and platform before committing files, prohibit traversal/absolute/drive/ADS paths, unsafe names, aliases/duplicates, symbolic and hard links and other special archive entries, require bounded extraction, and publish atomically without overwriting another installed SDK. Use the host-specific per-user storage directory. User-selected paths should stay preferred. Do not change system PATH or install global tools. Normal use of a selected SDK is separate from installation.

The public JSON fixture sdk-release-test-fixture.json is a test-only snapshot of the real 0.4.71 release metadata, not a production Latest source. Each extension uses its native IDE UX and language/runtime-specific implementation. Current official package names, checksums and archive layouts are verified against actual release assets.
