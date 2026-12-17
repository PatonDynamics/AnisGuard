# AnisGuard Windows quick start

AnisGuard installs one active app at `%USERPROFILE%\AnisGuard`. A dated ZIP,
its SHA-256 file, and the AI-assisted inventory prompt travel together. Do not
rename an unverified archive to “current” or “stable”.

## First install

1. Copy the dated AnisGuard ZIP and its `SHA256SUMS.txt` to the PC.
2. Verify the ZIP hash before extracting it.
3. Right-click the ZIP and choose **Extract All...**. Never run setup from
   inside the ZIP.
4. Close Codex, Antigravity, VS Code, and any other AI client that is currently
   using AnisGuard. This lets each client close its own AnisGuard MCP worker.
5. Open the extracted `AnisGuard-Release` folder and double-click
   `Setup-AnisGuard.bat`.
6. Use the single **AnisGuard** Desktop or Start Menu shortcut.

The supported active install is exactly `%USERPROFILE%\AnisGuard`; AnisGuard
does not belong inside a game or Blender project.

## Upgrade an existing PC

Run `WINDOWS_AI_INVENTORY_PROMPT.txt` in the AI assistant first. The inventory
is read-only and must report exact app, archive, shortcut, process, client
configuration, and project paths before anything is changed.

Setup moves the previous active app to
`%USERPROFILE%\.anisguard\upgrade-backups\AnisGuard-<timestamp>` before it
copies the replacement. That recovery copy is intentionally retained until the
new build passes the acceptance checklist.

## Cleanup means two different things

- **Old app copies:** after acceptance, remove only exact old AnisGuard ZIPs,
  extracted `AnisGuard-Release` folders, and a named upgrade backup. Never
  remove a game, Blender project, client profile, or `%USERPROFILE%\.anisguard`.
- **Old project modules:** inspect one user-supplied project path at a time.
  `Repair-Shield.ps1` is report-only by default and preserves memory,
  instructions, skills, hooks, configuration, and project folders. Execute a
  reversal only after its exact-path preview is reviewed.

Do not point repair at a drive, `%USERPROFILE%`, Documents, Downloads, or a
generic Projects parent. Do not use `Repair-My-PC.bat` as routine install or
upgrade cleanup.

## Connect a project

Open AnisGuard, use the full **Advanced** control surface, and select the exact
project folder. Apply the AnisGuard client adapter only for that selected
repository. Existing MCP entries—especially Blender—must remain untouched.
Repeat the preview and apply step separately for each project.

## Acceptance

Use `WINDOWS_FAMILY_ACCEPTANCE_CHECKLIST.txt`. A package test or visible config
entry is not enough: configured, process-observed, protocol-responsive,
client-loaded, package-provenance, and behavior-accepted evidence are separate.

If setup fails, keep the error visible, record its exact text, and do not delete
anything. The installer attempts to restore the previous complete app if the
copy step fails.
