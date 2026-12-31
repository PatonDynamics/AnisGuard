# AnisGuard Windows installation and upgrade

This guide covers the Windows adapter of the same canonical AnisGuard product
used on Linux. It does not describe upgrading Antigravity itself. The active app
path is `%USERPROFILE%\AnisGuard`; per-project AnisGuard bindings remain inside
the exact projects selected by the user.

## Artifact identity

Use a uniquely dated candidate. Keep these adjacent on the handoff drive:

- the candidate ZIP;
- `SHA256SUMS` (or `SHA256SUMS.txt`) with the ZIP's exact SHA-256;
- `INSTALL_WINDOWS_QUICKSTART.md` and the five `WINDOWS_*` prompt/checklist files shipped with the candidate.

In PowerShell, verify the copied ZIP before extracting it:

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath "C:\exact\path\to\candidate.zip"
```

The value must equal the candidate manifest. A matching hash proves artifact
identity, not Windows behavior.

## Preservation-first upgrade

1. Run the read-only inventory prompt and save its report.
2. Record exact current AnisGuard install, shortcut, client configuration,
   AnisGuard MCP process, and project paths.
3. Back up user-owned AnisGuard state and each client config before editing.
4. Close AI clients normally. Recheck for AnisGuard-owned `gem-core.exe mcp`
   children whose executable path is under `%USERPROFILE%\AnisGuard`.
5. Stop only those exact residual process IDs after their owning clients have
   closed. Never stop a process just because its name contains `mcp`, Python,
   PowerShell, Blender, Codex, Antigravity, or VS Code.
6. Extract the verified ZIP and run `Setup-AnisGuard.bat` from the extracted
   `AnisGuard-Release` folder.

Setup requires no administrator access for its normal per-user path. It moves a
previous `%USERPROFILE%\AnisGuard` folder to a timestamped directory below
`%USERPROFILE%\.anisguard\upgrade-backups`, installs a clean app copy, and
creates one Desktop plus one Start Menu shortcut. If copying fails, setup
attempts to restore the previous complete install.

For a portable launch, run `START_HERE_WINDOWS.bat` from the extracted folder.
To create Desktop and Start Menu shortcuts for that copy, run
`.\START_HERE_WINDOWS.bat --create-shortcuts` from PowerShell.

## Testing from a source checkout

The Windows test harness requires the compiled engine for the dashboard and
native MCP checks. Download and extract the Windows candidate from the
[Windows CI run for your source commit](https://github.com/PatonDynamics/AnisGuard/actions/workflows/ci.yml).
From the source checkout, pass both the extracted executable and its ZIP.

```powershell
.\tests\windows\Test-AnisGuardWindows.ps1 -RequireNativeMcp `
    -NativeBinaryPath 'C:\test\AnisGuard-Release\gem-core.exe' `
    -PackagePath 'C:\test\AnisGuard-Windows-candidate.zip'
```

## Local package probe

When Python is already installed, this optional probe uses only temporary
repository, memory, index, global-memory, and HeLa paths:

```powershell
python scripts\local_acceptance.py --native-probe --strict
```

Strict mode reads the native MCP server version and build provenance from the packaged
capability ledger. The MCP server's native version declared in the packaged capability ledger (currently 1.11.2)
is the only accepted version for this candidate. The probe validates protocol
identity, exact-scope rejection,
repository/global tier boundaries, workflow evidence, and the HeLa lifecycle.
It does not prove that Codex, Antigravity, or VS Code loaded the server. Do not
install Python only for this check; the PowerShell desktop backend is supported.

## One project at a time

For each game or Blender repository:

1. supply its exact absolute path;
2. inventory its existing `.agents`, `.codex`, `.gemini`, `.vscode`, `.mcp.json`,
   `AGENTS.md`, hooks, and MCP entries;
3. preview the AnisGuard adapter change;
4. prove the preview changes only AnisGuard's named entry and preserves Blender
   and every unknown entry byte-for-byte;
5. apply after acknowledgement, then restart that client and verify the exact
   repository binding.

Do not scan a drive, user profile, Documents, Downloads, or a generic Projects
parent. A loose non-Git project may be added manually by its exact folder.

## Old app copies versus project modules

Old app ZIPs, extracted release folders, and timestamped app backups are not
project modules. They may be reviewed for deletion only after acceptance.
`%USERPROFILE%\.anisguard` remains user-owned state.

Project modules require their own exact-path reversal. `Repair-Shield.ps1` is
report-only unless `-Execute` is supplied; even then, it removes only known
managed fragments and does not delete files, folders, memory, instructions,
skills, hooks, or configuration. `Repair-My-PC.bat` is not part of the routine
installation path.

## Runtime and HeLa lifecycle

AnisGuard's native MCP worker is a client-owned stdio child. Close the owning AI
client normally so it can close stdin and reap the worker. A worker remaining
after the client closes is a fault to inventory by exact executable path,
command line, parent PID, and age; it is not permission for broad process
termination.

HeLa has three process modes: `off`, `read_only`, and `learn`. The selected mode
is read when the MCP process starts, so changing it requires a fresh MCP process.
The conversation itself does not need to be discarded if the client can restart
that server cleanly; current Codex and Antigravity flows are most reliably
verified in a fresh client session.

## Evidence required before cleanup

Record these separately:

1. candidate ZIP hash and packaged build provenance;
2. installed executable/config paths;
3. one observed AnisGuard MCP worker for the selected client;
4. successful `begin_session` and `get_memory_status` at the exact project;
5. client-visible AnisGuard tools after restart;
6. one useful task plus one foreign-scope rejection;
7. preserved Blender and other MCP entries;
8. working reverse path and retained prior app backup.

Only then review exact old app copies for cleanup. Target-Windows behavior
remains unproven until this checklist is completed on the target computer.
