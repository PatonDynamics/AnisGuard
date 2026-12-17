# Native Windows testing framework

This framework makes the Windows release path substantially stronger than the
Linux-hosted PowerShell portability suite. It does not replace a real user
profile, installer, or fresh-IDE acceptance test.

## Run locally on Windows

From the source checkout:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\windows\Test-AnisGuardWindows.ps1 -RequireNativeMcp -NativeBinaryPath .\path\to\new\gem-core-1.10.0.exe
```

To test the actual archive rather than only source files:

```powershell
python .\scripts\package_release.py windows --native-binary .\path\to\new\gem-core-1.10.0.exe --output release-bundle\AnisGuard-Windows-candidate.zip
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\windows\Test-AnisGuardWindows.ps1 -RequireNativeMcp -NativeBinaryPath .\path\to\new\gem-core-1.10.0.exe -PackagePath .\release-bundle\AnisGuard-Windows-candidate.zip
```

Do not overwrite or rename an older `gem-core.exe` to satisfy this command.
Compile a new binary from the current `gem-core.cpp`, record its hash, and pass
that exact path through `--native-binary`. The packager preserves the older
source-tree executable and writes the selected candidate as `gem-core.exe`
inside the new archive only.

The output is JSON. Keep it with the candidate's SHA-256 and the Windows,
PowerShell, and client versions used for acceptance.

## What the harness proves

For source, and for an extracted candidate ZIP when supplied, it creates a new
temporary profile, state directory, workspace, port, global-memory directory,
and native index. It then verifies:

- `server.ps1` starts and serves its authenticated local API;
- the capability catalogue reads the packaged shared adapter contract, remains
  metadata-only, classifies fixed roots and declared versions, includes bounded
  provenance/hash and duplicate-candidate evidence, does not expose capability
  bodies, and rejects POST with HTTP 405;
- runtime adapter preview is read-only; apply needs `confirm: APPLY`; apply and
  reverse preserve unrelated Codex and Antigravity configuration;
- `gem-core.exe mcp` identifies as native 1.10.0, exposes the exact repository
  and global tier enums, reports health schema 2 and
  `3_repository_plus_3_global`, proves repository `source` excludes memory,
  proves global-core provenance comes only from `global_core.md`, and rejects a
  foreign repository scope; it also exercises long-rotation HeLa hub
  proposal, explicit SHA-256-receipted core approval, and exact reversal;
- an extracted candidate has the expected allowlisted runtime, UI, and help
  files, and excludes local agent state and test trees.

The process inherits only the synthetic profile variables used by `server.ps1`.
The harness hashes the real `%USERPROFILE%\.anisguard\config.json` before and
after the server test and fails if it changes. It never runs the installer,
creates shortcuts, opens a browser, or touches a project outside its temporary
workspace.

## CI role

The `windows-native-contract` job in `.github/workflows/ci.yml` enters the MSVC
x64 build environment, compiles `gem-core.cpp` into a new ephemeral native
candidate, passes that exact path to the packager, and runs this harness on the
source and extracted archive. It uploads and publishes nothing. It
complements—not replaces—the Linux job's Python, frontend, C++ and
Linux-hosted PowerShell checks.

## Still manual before giving a release to a user

The harness records these honestly as `not_tested`:

1. a fresh Codex, Antigravity, and VS Code client loading the advertised MCP
   tools on the target machine;
2. a user-visible scoped retrieval task in those fresh clients;
3. install and upgrade on a messy but backed-up Windows profile, including
   launcher creation, Panic, Undo, repair, and recovery of the previous app;
4. SmartScreen/code-signing experience and the exact user-facing package hash.

Run those steps on the target PC before calling a build behavior-accepted.
