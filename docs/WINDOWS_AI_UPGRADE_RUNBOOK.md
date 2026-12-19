# Windows upgrade with an AI assistant

> **Prefer a direct manual install/upgrade?** Start with [Windows installation and upgrade](WINDOWS_INSTALL_GUIDE.md). Use this runbook if you want an AI assistant to guide the inventory, backup, and verification steps (from a downloaded release ZIP or optional USB drive).

Status: **source-verified preparation; target Windows acceptance open.**
Prepared 2026-09-11; installer/recovery guidance reviewed 2026-10-06.
Before activation, record the final ZIP filename/SHA-256, complete file manifest,
native Windows test result, target PC, AI client/version, and exact project.
Source inspection on Linux is not native Windows acceptance. Do not choose an
older archive merely because it is named AnisGuard-Windows.zip.

**Scope:** this runbook upgrades AnisGuard itself with help from an AI assistant.
It does not upgrade Antigravity. Preservation-first Antigravity upgrades are a
separate external-application workflow and must not decide how long obsolete
AnisGuard binaries or ZIPs remain on the Windows PC. Preserve user settings,
memory, conversations and recovery receipts; after the new AnisGuard build is
accepted, the exact ownership-proven old AnisGuard installation, archive and
modules may be cleaned up through a separate reviewed action.

## For the person using the PC

1. Keep the existing app temporarily, and preserve projects, chats, settings,
   memory, receipts, backups, and old USB contents until the replacement is
   verified and the exact cleanup targets are shown.
2. Give the assistant this runbook and the new release manifest. Let it inspect
   the PC and prepare a backup/change preview.
3. Choose one real project and one AI client for the first acceptance check.
4. After verified backups, deactivate only the identified old AnisGuard
   processes, tasks, and conflicting bindings.
5. Run the verified PowerShell Setup with `-NoLaunch` from a fresh extracted
   folder. Inspect the install/shortcut receipts and installed hashes, then
   launch the Desktop shortcut once. Retire conflicting old wiring first.
6. Open a fresh client session and verify scope, tools, and a small real task.
   Retain recovery material after success.

“Cleanup” here means retiring conflicting active wiring. Old app bytes and user
state remain recoverable. Deleting old ZIPs or backups is a separate later choice.

## Paste this into the AI assistant on the Windows PC

> Follow WINDOWS_AI_UPGRADE_RUNBOOK.md for this PC only. Start read-only.
> Confirm Windows and my exact AI client/version, the release ZIP and manifest,
> the existing installation, one project, and a private local backup destination.
> Show exact targets before writing. Preserve the old app, shortcuts, tasks,
> project state, client configuration, chats/history, and AnisGuard recovery data.
> Never print credentials or raw chats. Save a short local handoff before asking
> me to close the client hosting this conversation.
>
> Verify archive/file hashes and backup hashes before detaching old wiring.
> Require ownership evidence, exact before/after state, a pending receipt, drift
> refusal, atomic file replacement, and post-verification for each change.
> Never kill all PowerShell, Python, AI-client, or gem-core processes. Never
> recursively delete .agents, .codex, .gemini, chats, memory, plugins, recovery
> data, or mixed settings. A matching name or marker alone is not ownership proof.
>
> Do not import the developer PC's configuration, identity, memory, credentials,
> or Linux paths. Reuse this PC's reviewed settings deliberately. Install only
> after package and preservation gates pass. The actual installer is
> Setup-AnisGuard.ps1 with -NoLaunch; it has no custom-target or preview switch.
> Keep its pending/progress install receipt and shortcut receipt. Verify installed
> bytes before launching once; unresolved receipt or backup drift needs inspection.
> Configure one chosen project/client and restart that client. Separate package,
> process, protocol, client-loaded, and behavior evidence. If a receipt, hash,
> ownership claim, or scope is uncertain, preserve the item, explain the exact
> unresolved step, and continue independent preparation.

## 1. Resolve the target and delivery inputs

Use ordinary, non-administrator PowerShell. Fill the blank variables from the
reviewed target plan; never guess a drive letter, project, or client:

~~~powershell
$ErrorActionPreference = 'Stop'
$UpgradeZip = ''                  # Exact new ZIP on USB or local disk.
$UpgradeExpectedSha256 = ''       # Trusted delivery manifest.
$UpgradeStage = ''                # Fresh absent local extraction directory.
$UpgradeBackupRoot = ''           # Fresh private local recovery directory.
$UpgradeRepo = ''                 # One exact existing project.
$UpgradeClient = ''               # Confirmed supported client: codex or antigravity.
$UpgradeGlobalMemoryRoot = ''     # Reviewed existing local global-memory directory.
$UpgradeInstall = Join-Path $env:USERPROFILE 'AnisGuard'

Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, OSArchitecture
$PSVersionTable.PSVersion
Get-Command powershell.exe, py, python -ErrorAction SilentlyContinue | Select-Object Name, Source
~~~

Record the actual client executable/version from the installed app or About
screen. An installed client is not proof it loads this package. Do not install
a new AI client, change global execution policy, or add Python just to turn an
unavailable optional check into a pass.

The local target plan must record:

| Item | Evidence required |
| --- | --- |
| Delivery | ZIP hash, complete file list/hashes, product/native versions, build provenance, Windows test result |
| Installation | Old/new exact paths, type, size, reparse-point check, launcher targets |
| Project | Exact path, Git/worktree status where applicable, protected files |
| Client | Executable/version, configuration paths actually consumed, process parent/child relationship |
| Continuity | Located chat/history/profile stores, including SQLite sidecars where present |
| Recovery | Exact private local target outside source trees, sufficient space, verified inventories/hashes |
| Changes | Exact stale process/task/binding, ownership evidence, before/after state, reversal |

Inspect these known candidates only when present: the old install;
%USERPROFILE%\.anisguard; the selected project's .agents, .codex and AGENTS.md;
%USERPROFILE%\.codex; and %USERPROFILE%\.gemini. Discover the selected client's
actual AppData profile/history stores from its installation and bounded metadata.
These candidate names are neither a complete chat-backup inventory nor permission
to remove anything. Preserve dirty tracked/untracked project work, existing
recovery receipts, global memory, and user-installed extensions.

Inspect shortcuts at the resolved Desktop and Start Menu: AnisGuard.lnk,
AnisGuard - Remove Shield.lnk, and AnisGuard - Visual Work Tree.lnk. Read TargetPath,
Arguments and WorkingDirectory through WScript.Shell.CreateShortcut. The helper
requires exact current runtime target, arguments and working directory; a name or
description alone is insufficient. Unknown named collisions, including legacy
launchers without verified target provenance, block replacement. Removal preserves
unknown links and mixed Start Menu contents. Inspect them with the owner.

## 2. Verify and stage the exact package

The producer must supply the complete manifest and separately label native
Windows evidence for this exact candidate. A not-run Windows result is preparation
only; it cannot be relabelled as target acceptance. The source allowlist is scripts/package_release.py.
Windows ZIPs use the root AnisGuard-Release/. The source-only Windows harness is
not included in public ZIPs.

~~~powershell
if (-not $UpgradeZip -or -not $UpgradeStage -or $UpgradeExpectedSha256 -notmatch '^[0-9a-fA-F]{64}$') {
    throw 'Complete the reviewed delivery variables first.'
}
if (Test-Path -LiteralPath $UpgradeStage) { throw 'Stage must be absent.' }
$UpgradeObservedHash = (Get-FileHash -LiteralPath $UpgradeZip -Algorithm SHA256).Hash
if ($UpgradeObservedHash -ine $UpgradeExpectedSha256) { throw 'ZIP hash mismatch.' }

Add-Type -AssemblyName System.IO.Compression.FileSystem
$UpgradeArchive = [IO.Compression.ZipFile]::OpenRead($UpgradeZip)
try {
    $UpgradeEntryNames = @($UpgradeArchive.Entries | ForEach-Object { $_.FullName })
    foreach ($UpgradeEntry in $UpgradeEntryNames) {
        if (-not $UpgradeEntry.StartsWith('AnisGuard-Release/') -or $UpgradeEntry.Contains('..') -or $UpgradeEntry.Contains(':') -or $UpgradeEntry.Contains([char]92)) {
            throw "Unexpected archive path: $UpgradeEntry"
        }
    }
    if (@($UpgradeEntryNames | Group-Object | Where-Object Count -gt 1).Count) {
        throw 'Duplicate archive paths require review.'
    }
    $UpgradeEntryNames
} finally { $UpgradeArchive.Dispose() }
# Compare the complete list with the release manifest before extraction.
Expand-Archive -LiteralPath $UpgradeZip -DestinationPath $UpgradeStage
$UpgradeRelease = Join-Path $UpgradeStage 'AnisGuard-Release'
$UpgradeRequired = @(
    'Setup-AnisGuard.bat', 'Setup-AnisGuard.ps1', 'START_HERE_WINDOWS.vbs',
    'START_HERE_WINDOWS.bat', 'Create-Desktop-Shortcuts.ps1',
    'Workspace-Shield-Pro.bat', 'server.py', 'server.ps1', 'gem-core.exe',
    'capability_ledger.json', 'runtime_resolver.py', 'client_binding.py',
    'scripts/manage_client_binding.py', 'scripts/local_acceptance.py',
    'Deploy-Shield.ps1', 'Remove-Shield.ps1', 'Repair-Shield.ps1',
    'Enable-AutoShield.ps1', 'launch_readiness.py',
    'scripts/launch_readiness.ps1', 'docs/WINDOWS_AI_UPGRADE_RUNBOOK.md',
    'ui/index.html', 'ui/app.js', 'ui/style.css'
)
foreach ($UpgradeRelative in $UpgradeRequired) {
    $UpgradeFile = Join-Path $UpgradeRelease $UpgradeRelative
    if (-not (Test-Path -LiteralPath $UpgradeFile -PathType Leaf)) {
        throw "Required package file missing: $UpgradeRelative"
    }
    Get-FileHash -LiteralPath $UpgradeFile -Algorithm SHA256
}
~~~

This short required-file list is only a quick gate. Compare **every** extracted
file with the complete manifest before executing package code; reject extra,
missing, changed, or reparse-point entries. Verify all generated contracts are
included. Expected native version is in capability_ledger.json at
registry.mcp.native.version; provenance is registry.build_provenance. Compare
both with the delivery record.

This runbook is now on the Windows package allowlist. Verify its packaged hash
against the exact dated delivery manifest. The earlier preserved 6 October
candidate does not contain it; only the newly built upgrade candidate can be
described as shipping these instructions.

A release maintainer with a matching source checkout on native Windows can run:

~~~powershell
$UpgradeSourceCheckout = '' # Resolve and verify matching source before running.
if (-not $UpgradeSourceCheckout) { throw 'Matching source checkout required.' }
$UpgradeHarness = Join-Path $UpgradeSourceCheckout 'tests/windows/Test-AnisGuardWindows.ps1'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $UpgradeHarness -RequireNativeMcp -PackagePath $UpgradeZip
if ($LASTEXITCODE -ne 0) { throw 'Native Windows gate failed.' }
~~~

Do not invent that harness inside the public ZIP. If Python already works, the
additional packaged temporary-fixture check is:

~~~powershell
Push-Location $UpgradeRelease
try {
    python scripts/local_acceptance.py --native-probe --strict
    if ($LASTEXITCODE -ne 0) { throw 'Local acceptance failed.' }
} finally { Pop-Location }
~~~

Use a verified py -3 invocation instead when that is the available interpreter.
If neither works, record the Python report as unavailable. The PowerShell app
path exists independently. Missing native Windows acceptance is still an explicit
release gap, not a pass supplied by a Linux run.

## 3. Preserve state and establish recovery

Save the AI's plan and handoff outside the project before closing its host client.
For consistent chat/profile database backups, close the exact client normally.
Resume from the handoff if needed. Stop only verified old AnisGuard activity as
described in section 4 before the final consistent snapshot. Preserve initial
process/task inventories and task XML before any stopping.

Choose a fresh backup destination outside .anisguard, the install, and every
source target. Review sizes/free space first. Copy the complete old app, affected
profile/history stores, relevant project state, and exact shortcuts. Keep backups
private and local; do not paste credentials or chats into reports.

For one reviewed ordinary directory, use a unique fresh destination:

~~~powershell
$UpgradeBackupSource = ''       # One exact reviewed source.
$UpgradeBackupDestination = ''  # Fresh path within UpgradeBackupRoot.
# First refuse source/destination overlap and unresolved reparse points.
if (-not $UpgradeBackupSource -or -not $UpgradeBackupDestination) {
    throw 'Resolve one backup pair first.'
}
if (Test-Path -LiteralPath $UpgradeBackupDestination) {
    throw 'Backup destination must be absent.'
}
robocopy $UpgradeBackupSource $UpgradeBackupDestination /E /COPY:DAT /DCOPY:DAT /XJ /R:1 /W:1
$UpgradeCopyExit = $LASTEXITCODE
if ($UpgradeCopyExit -ge 8) { throw "Backup copy failed: $UpgradeCopyExit" }
~~~

Do not use /MIR, /PURGE, or move mode. /XJ avoids junction traversal but does not
prove their contents were preserved: inventory all reparse points before copying
and resolve them separately. Copy individual files with Copy-Item -LiteralPath
to an absent destination. This recipe preserves ordinary file data, attributes
and timestamps; it is not a system image. Record required ACL, alternate-stream,
or special-file preservation separately.

Copy success alone is insufficient. The AI must record each file's relative path,
length, SHA-256 and relevant metadata; compare source and backup manifests; then
rehash the source to detect writes during copying. Record absent original targets.
Mismatches, unreadable files, unresolved links, and changing databases block
mutation of their targets.

For each mutation, write a pending receipt **before** changing state: exact target
and type, ownership evidence, approved operation, original bytes or task XML and
hashes, expected post-state/hash, backup location, and reversal. File changes use
a staged file in the same directory and atomic replacement after rechecking the
pre-hash. Finalize only after post-verification. Tasks/processes need exact identity
and observed state transitions as well as preserved configuration. Retain receipts
and displaced bytes after reversal.

## 4. Deactivate verified old wiring before Setup auto-launches

First inspect without stopping anything:

~~~powershell
Get-NetTCPConnection -LocalPort 8488 -State Listen -ErrorAction SilentlyContinue | Select-Object LocalAddress, LocalPort, OwningProcess
Get-CimInstance Win32_Process |
    Where-Object { $_.Name -in @('gem-core.exe', 'python.exe', 'pythonw.exe', 'powershell.exe', 'pwsh.exe', 'wscript.exe') } |
    Select-Object ProcessId, ParentProcessId, Name, ExecutablePath, CommandLine
Get-ScheduledTask |
    Where-Object TaskName -like '*AnisGuard*' |
    Select-Object TaskPath, TaskName, State, Actions, Principal
~~~

Review locally; command lines can contain private values. Narrow follow-up to the
selected entries. Match an old runtime to its app path, selected client and project.
Close its owner normally. If a remaining process needs stopping, preview its exact
PID, creation identity, executable and parent; write the receipt; recheck those
values; stop only that PID. No wildcard/name-based kill command is authorized.

For an owned scheduler task, first export XML with Export-ScheduledTask, hash the
saved XML, record state/actions/principal and write the pending receipt. Then
disable the reviewed exact name/path without deleting registration:

~~~powershell
$UpgradeTaskName = '' # Reviewed exact name.
$UpgradeTaskPath = '' # Reviewed exact path.
# Prior receipt, XML backup and identity checks are mandatory.
if (-not $UpgradeTaskName -or -not $UpgradeTaskPath) { throw 'Task not selected.' }
Disable-ScheduledTask -TaskName $UpgradeTaskName -TaskPath $UpgradeTaskPath
# If this same owned task was running, stop it only after reviewing that action:
# Stop-ScheduledTask -TaskName $UpgradeTaskName -TaskPath $UpgradeTaskPath
Get-ScheduledTask -TaskName $UpgradeTaskName -TaskPath $UpgradeTaskPath | Select-Object TaskPath, TaskName, State, Actions, Principal
~~~

Enable-AutoShield.ps1 -Disable deletes its fixed task registration, so this
preservation-first retirement does not use it.

Inspect both project and user-host MCP configuration for old install/extraction
paths. Detach a conflicting entry only with actual ownership evidence, a complete
saved preimage, a reviewed exact structured-key/block change, pre/post hashes,
and atomic replacement. Preserve unknown keys and other servers. A legacy marker
alone is insufficient. A valid existing receipt may offer reversal, but inspect
the state it restores first: do not reverse blindly into an even older binding.
Without sufficient evidence, retain the entry and block that client's activation
until the exact conflict is resolved.

Temporarily retain the exact old AnisGuard application directory and candidate
ZIP through replacement and rollback verification. They need not remain after
acceptance. Cleanup must list exact ownership-proven old AnisGuard binaries,
archives and modules separately from user settings, memory, conversations and
recovery receipts. Do not use Remove-Shield.ps1, Repair-My-PC.bat or repair
-Execute as generic pre-install cleanup. For a specifically reported
wrong-folder problem, this bounded command is report-only:

~~~powershell
$UpgradeRepair = Join-Path $UpgradeRelease 'Repair-Shield.ps1'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $UpgradeRepair -TargetDirectory $UpgradeRepo -NonInteractive -Json -MaxDepth 2 -MaxDirectories 200
~~~

Findings still need a separate precise mutation preview. Older instructions,
memory, hooks and project content are preserved.

## 5. Install the verified candidate

Confirm the old destination is an ordinary owned app directory, not a link or
mixed user folder. Refuse a stage inside the install or a user-owned shortcut
collision. Ensure backups still match and stale processes/tasks cannot rewrite
the destination. Resolve the owner of port 8488 before activation.

~~~powershell
$UpgradeSetup = Join-Path $UpgradeRelease 'Setup-AnisGuard.ps1'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $UpgradeSetup -NoLaunch
if ($LASTEXITCODE -ne 0) { throw 'Setup failed; preserve output and inspect recovery.' }
~~~

The actual installer:

- Uses fixed %USERPROFILE%\AnisGuard. `-NoLaunch` defers activation; the default
  still launches after installation. There is no custom-target or preview switch.
- Checks ordinary, disjoint paths and records complete source/prior-app inventories
  in %USERPROFILE%\.anisguard\upgrade-backups\Install-AnisGuard-<date>-<id>.json
  before the first app rename. Pending interruption state blocks a blind rerun.
- Uses GUID-qualified, no-merge old/incoming/failed app paths. It verifies copied
  bytes before atomic activation and keeps both Setup files out of the install.
- Stages the two primary shortcuts after COM/ownership preflight and retains exact
  displaced bytes plus a receipt under AppData\AnisGuard\shortcut-recovery.
  Canonical current-runtime links are managed; unknown collisions are retained.
- On copy or shortcut failure, preserves the failed new app and restores the
  verified old app when recovery has no collision or drift. Later failures reverse
  applied shortcuts before app restoration. Recovery errors retain all evidence.
- Unblocks verified extracted/installed files. Independent configuration/chat/task
  backups remain necessary; the app transaction does not restore those stores.

Record the exact old-app backup path produced. Compare installed hashes with the
manifest, allowing only the documented missing Setup files. Reinspect shortcuts:
their arguments must resolve to the canonical install, not USB/stage/backup.
The standard VBS shortcut starts server.ps1 directly. Python being installed
does not prove that the standard shortcut uses Python. Do not rerun Setup just
because the browser stayed on an old page.

## 6. Review preferences and attach one client

Keep this PC's reviewed preferences. The app preference store is
%USERPROFILE%\.anisguard\config.json. Deployed project settings are in
<project>\.agents\shield_config.json. Running MCP state is independently verified.
General Apply saves defaults and can also change global Antigravity/prompt settings;
it is not a harmless preview. Workflow/budget sliders autosave; ordinary toggles
require Apply.

Show saved versus deployed workflow depth, evidence budget, global-context mode
and binding. Resolve differences before deployment. Leave Auto-Shield disabled
through first acceptance. Deploy only the chosen exact project after previewing
file changes and preserving its content. Opening the UI does not deploy or reload MCP.

Use the app's repository runtime preview/apply controls for supported project
adapters. A project adapter does not prove its IDE/desktop host consumes it.
For a confirmed user-host Codex/Antigravity binding with already working Python,
the packaged helper supports this exact sequence:

~~~powershell
$UpgradeBindingTool = Join-Path $UpgradeInstall 'scripts/manage_client_binding.py'
$UpgradeBindingReceipt = '' # Fresh exact receipt directory within UpgradeBackupRoot.
$UpgradeBindingArgs = @('--client', $UpgradeClient, '--repo', $UpgradeRepo,
    '--runtime-root', $UpgradeInstall, '--global-memory-root', $UpgradeGlobalMemoryRoot)
$UpgradeBindingText = & python $UpgradeBindingTool preview @UpgradeBindingArgs
if ($LASTEXITCODE -ne 0) { throw 'Binding preview refused.' }
$UpgradeBindingPlan = ($UpgradeBindingText -join [Environment]::NewLine) | ConvertFrom-Json
$UpgradeBindingPlan
# Review exact target/action/hashes and preservation of unrelated content first.
# Repeat preview with --show-post-content to inspect its full post-image privately.
if (-not $UpgradeBindingPlan.available -or -not $UpgradeBindingReceipt) {
    throw 'Approved available preview and fresh receipt path required.'
}
& python $UpgradeBindingTool apply @UpgradeBindingArgs --expected-pre-hash $UpgradeBindingPlan.pre_hash --expected-post-hash $UpgradeBindingPlan.post_hash --receipt-dir $UpgradeBindingReceipt
if ($LASTEXITCODE -ne 0) { throw 'Binding apply refused; preserve evidence.' }
~~~

The helper targets this user's .codex/config.toml for Codex or
.gemini/config/mcp_config.json for Antigravity. It binds one exact project; do not
create a user-host entry for every repository or assume automatic switching.
Its global-memory directory must exist and belong to this PC's reviewed setup.
If Python is absent, the PowerShell project-adapter UI is not a substitute for
this distinct host-binding helper. Resolve the actual supported client path
before activating that client.

## 7. Acceptance and reversal

Record pass, fail or unavailable for each layer:

| Layer | Evidence |
| --- | --- |
| Package | ZIP and installed hashes, versions, exact build provenance |
| Process | Port owner/native executable point to the new canonical install |
| Protocol | Fresh scoped begin_session/get_memory_status succeed for UpgradeRepo and match delivery provenance |
| Client loaded | Fresh trusted client exposes expected tools and exact project scope |
| Behavior | Small read-only task uses real project continuity and returns evidence-backed results |
| Persistence | Reopened app retains saved preferences; deployed/runtime states remain separately checked |
| Preservation | Chats accessible; other servers/settings, project work, memory, receipts and old app preserved |

Save the handoff before restarting the client hosting the upgrade conversation.
Closing a browser does not necessarily stop server.ps1; closing the settings app
does not stop a separate client-owned MCP process. Check processes, not windows.

On failure, stop further deployment and retain the failed candidate and errors.
For a helper-managed binding, current bytes must still match its receipt:

~~~powershell
& python $UpgradeBindingTool reverse --receipt-dir $UpgradeBindingReceipt
if ($LASTEXITCODE -ne 0) { throw 'Reverse refused; retain current and saved state.' }
~~~

Never force drifted reversal. App restoration needs a separate reviewed receipt:
close only verified processes, preserve the failed install at an approved absent
path, restore the verified old app to the canonical destination, and restore
saved shortcuts/task/binding state only when current post-state still matches
the upgrade record. The installer has no general app-rollback switch. Its progress receipt names
exact old, incoming and failed paths plus inventories for reviewed interrupted
recovery. A shortcut-only `-RecoverReceipt` requires matching scope, preimages
and current post-state; it does not restore the app or client/task/chat stores.

Do not restore whole profile/chat directories over newer conversations. Recover
only the intended receipt-bound change, retaining displaced current bytes. Old
AnisGuard ZIPs and application backups may be removed after accepted replacement
through a separately previewed cleanup; user containers, settings, memory,
conversations and recovery receipts are not old application modules and remain.

## Source basis and remaining release work

Verified against Setup-AnisGuard.ps1, Create-Desktop-Shortcuts.ps1,
START_HERE_WINDOWS.vbs, Enable-AutoShield.ps1, Repair-Shield.ps1,
runtime_resolver.py, client_binding.py, scripts/manage_client_binding.py,
scripts/local_acceptance.py, tests/windows/Test-AnisGuardWindows.ps1,
scripts/package_release.py, server.py, server.ps1 and ui/app.js.

This draft does not claim native Windows execution, a finalized archive, a tested
target-PC upgrade, or complete cross-client parity. Before delivery, resolve section
1, verify this runbook's package inclusion or separate delivery hash, run the
actual Windows package gate, and attach its evidence.
