# Using AnisGuard, from setup to everyday work

This is a process guide, not an installation approval or a second task ledger. [The capability ledger](../capability_ledger.json) owns availability and task status.

AnisGuard helps your coding AI work in the right project, recover useful decisions, choose relevant local evidence, follow your working preferences, and apply supported editor and recovery controls. You keep chatting in your AI app. AnisGuard does not supply a replacement chat window. Applied project/settings files remain when the panel closes; retrieval belongs to the connected client process, and scheduled work has its own lifecycle.

It cannot sit in front of every provider API request or rewrite everything entering and leaving a model. It controls its own retrieval, managed project files, and supported client settings/hooks; the AI client controls its chat, model, provider requests, and whether it calls AnisGuard. A high cache percentage means input was reused. It does not establish useful recall, less work, lower bills, or a correct answer.

## Start with one project

The intended complete journey is **choose project → choose working style → review changes → apply → open AI → check the connection → work**. The complete controls are now the public default. The incomplete Guided flow is preserved only as an internal preview while its useful teaching is folded into this single surface; it is not presented as a second product path. Opening an app never silently performs setup.

Use the following routes for the source build. Buttons are named as they appear in [the shared interface](../ui/index.html). Read the operational log after each action; a green selection alone is not a completed change.

### 1. Install or update AnisGuard

**Why / when:** Put a verified build on the computer before connecting a project, or replace a known older installation.

**Steps:** Obtain the dated package and matching file/hash manifest. Keep the old installation, project changes, chats, settings and recovery material. Have the assistant identify this PC, client and exact targets before installation. Windows users follow [the Windows upgrade runbook](WINDOWS_AI_UPGRADE_RUNBOOK.md); it remains **draft, not cleared for installation** until its target and artifact checks pass. Linux setup is [Setup-AnisGuard.sh](../scripts/linux/Setup-AnisGuard.sh); it preserves an existing installation before replacing it and creates launchers. Installing the app does not configure every project.

**Success:** The chosen launcher opens the verified installation; then complete the project/client checks below. **Scope:** The installation and its shortcuts; project/client setup is separate. **Undo:** Keep the previous installation and the reviewed restoration instructions. A source test is not proof that this PC's upgrade or rollback worked.

### 2. Choose the folder you actually work in

**Why / when:** Keep one project's evidence and settings separate from another project's.

**Steps:** Enter the exact project folder under **PROJECT FOLDER**, click **SCAN**, and keep only the intended repository checked under **MCP CLIENT ADAPTER**. A scan discovers candidates; it does not deploy anything. For a plain folder, **ADD EXCLUSIONS** adds only exclusion files. **INIT GIT + EXCLUSIONS** additionally initializes Git; use it only when that is wanted.

**Success:** The displayed folder is the project intended, and only that repository is selected for setup. **Scope:** Scanning is read-only; the two exclusions actions write to the supplied folder. **Undo:** Selecting a different folder undoes selection, not earlier file changes. Use recorded recovery for exclusion changes; do not delete project metadata to reverse a mistaken selection.

### 3. Save choices, then apply them to the project

**Why / when:** Set working preferences and install the project instructions, exclusions and memory support you chose.

**Steps:** Open **ADVANCED → ANISGUARD SUITE**, expand relevant cards, and read each **?**. **SAVE CHOICES** stores app-wide starting preferences only; it does not write a project, editor profile, Antigravity profile, scheduler, or running process. After confirming the checked projects and saving your choices, **DEPLOY SHIELD** prepares a read-only review. Inspect the exact file changes, including any episodic/archive rotation, and the separately listed shared-memory, indexing and scheduler scopes. Choose **Apply reviewed changes** to proceed, or **Cancel** to leave project files unchanged. If files, saved choices or the deployment source changed, request a new review. Project deployment does not change `.vscode/settings.json`; editor-profile choices are applied only through the separate **OPTIMIZE VS CODE** action. Antigravity user-profile choices have their own **APPLY SAVED ANTIGRAVITY SETTINGS** action and confirmation inside the Antigravity card. The review uses the existing deployers in isolated temporary copies, then applies their exact proposed bytes. It refuses ambiguous markers, duplicate JSON keys, linked targets and changed preimages. Files over 8 MiB require assisted review. The recovery directory is shown before apply and the exact receipt is printed afterward.

**Success:** Saving reports preference-only success. Deployment reports completion only after the backend confirms the deployer and requested follow-ups completed; a completed HTTP request alone is not success. Missing results, interrupted streams, and failed follow-ups remain visibly unconfirmed or failed. Both deployers check existing structured settings across the selected projects before project writes; invalid settings are preserved and stop deployment. Write, backup and index failures stop completion, but some files may already have changed: review the output before retrying. Project-file apply records preimages and expected postimages before its first write, uses atomic replacement per file and verifies the result. A failure retains a pending/failed receipt for reviewed recovery; it does not automatically roll back earlier writes. Concurrent external edits cannot be excluded atomically across multiple files. The lower-level CLI and legacy `/api/deploy` route retain their existing direct-deployment behavior; the new review contract applies to the panel’s `/api/deployment-plan` path. Check the selected project's files after reopening, then verify the running AI client separately. Both backends include requested rotation in the reviewed deployment file transaction before indexing. The legacy direct `/api/deploy` path still reports rotation unavailable on the PowerShell fallback; it does not silently claim completion. **Scope:** Defaults are app-wide templates; deployment uses only the checked repositories and leaves other repositories at their previously applied values. Antigravity and editor-profile settings have separate, explicitly labelled wider-scope actions. **Undo:** Expand **Restore deployment files**, keep the original projects-folder target, enter the receipt directory, then choose **Review restoration → Restore reviewed files**. The receipt restores only the reviewed text files, preserves displaced bytes, and refuses edited or damaged evidence. It can resume an interrupted file restoration after another review. It restores the exact reviewed episodic/archive bytes when rotation was included. It does not restore generated indexes, scheduler state, later memory changes or running clients. A later checkpoint or rotation that changed a receipted file causes drift refusal and needs assisted recovery. Never remove recovery directories to bypass a refusal. **UNDO LAST ACTION** remains the separate profile-file undo control.

The **Workflow Exploration → Saved, applied and running settings** detail reads the exact first checked project. It compares 14 generated workflow/retrieval settings with the saved choices and shows project-local client scope/path/mode readback separately. **REFRESH SETTINGS STATE** only reads; saving choices, applying/restoring project or client files, and switching projects refresh that evidence. Same-folder scans preserve the selected set. A newly discovered project is not silently added to it. Missing or invalid files remain explicit; defaults are labelled as unsaved defaults.

On Linux, existing same-user native MCP workers can supply exact-repository startup HeLa mode and executable identity. Indexing workers and foreign scopes are excluded; other environment values are not returned. A worker mode or executable mismatch requires reviewing its client file and restarting the owning AI client, including when changing HeLa to **off**. The Windows/Python-free backend cannot verify an existing worker's environment and exact scope and reports that boundary explicitly. Disk and process evidence do not prove that the host loaded all settings; run the fresh-client check in process 4. Project-local binding absence is not evidence that a separate user-host connection is missing. This view covers local retrieval and startup controls, not editor-wide settings, scheduler/index/rotation recovery, or hidden host-model reasoning.

### 4. Connect and open the AI app

**Why / when:** Let the AI in this project call AnisGuard, especially after installation or changing its working mode.

**Steps:** In **MCP CLIENT ADAPTER**, select only the intended repository and Antigravity or Codex. Click **PREVIEW** or **REVIEW & APPLY**, inspect the exact client-file changes, then choose **Apply reviewed changes**. Cancel leaves files unchanged. The selected set, native runtime/source, repository workflow settings and current client files are bound to that review; drift requires a new review. Keep the returned recovery receipt directory. Unmanaged Codex entries, ambiguous markers, linked/read-only files and invalid MCP JSON require assisted review. Files are limited to 8 MiB. The Python path additionally validates TOML syntax; the PowerShell fallback checks managed-marker boundaries and preserves other TOML text without a full TOML parser. Use the explicit client launcher when it is available, or open the client normally at the same exact project. Prepare the connection check below for the fresh chat. Close/reopen the relevant client process when settings require a fresh MCP worker. A terminal option opens a folder in a terminal; it is not itself an AI connection.

**Success:** A fresh AI session can perform the check below. **Scope:** The adapter writes project-local bindings; app launch starts the named executable. **Undo:** Enter the receipt directory and choose **REVIEW RESTORATION**, then **Restore reviewed files**. This restores exact previous bytes, including a prior AnisGuard binding, and preserves displaced bytes. Files created by that apply are detached only after preservation. Changed or corrupt files/receipts cause refusal. A failed/interrupted operation retains recovery evidence and can be reviewed again. This is per-file atomic recovery, not a filesystem-wide atomic commit. Closing the launched app undoes opening it, not configuration.

Paste into the AI chat, replacing the bracketed folder:

> Check AnisGuard for this project: [exact project folder]. Call its begin_session and get_memory_status tools with that exact scope. Report the folder and build they return. If the tools are unavailable, say so and identify the setup step still needed. Then find one earlier decision relevant to my current task, cite its source, and say when there is no matching evidence. Do not change files for this check.

Tools working establishes a connection; retrieving the correct decision establishes useful continuity for that example. Neither proves every future answer correct. If the app cannot be opened automatically, open it normally and select the same project. Windows PowerShell fallback can lack the safe launcher adapter; installing another client is not an automatic remedy.

## Use the controls for a reason

### 5. Choose investigation effort and evidence size

**Why / when:** Use a narrow investigation for a small task, broader exploration for difficult debugging or research, and enough local evidence to answer accurately.

**Steps:** Use **WORKFLOW EXPLORATION DEPTH** to choose a named working style. Workflow changes save a default preference; inspect its saved/applied status and deploy before assuming the project changed. Adjust **LOCAL EVIDENCE PACKET BUDGET** independently. Follow the same save/deploy/check sequence. Reopen the AI when the displayed process mode changes. **SAVE EXPERIMENT PREFERENCE** in the Codex context experiment saves intent only; it does not change the live chat limit.

**Success:** The project and fresh process report the intended settings, and a real task still retrieves the evidence it needs. **Scope:** Workflow requests investigation breadth; packet size limits AnisGuard's local retrieval. Neither sets model effort, permissions, total chat size or spending. **Undo:** Restore the prior values and apply/recheck them. A saved Research/82 preference alongside an applied Exploratory/70 process is a pending deployment, not evidence that 82 is running.

### 6. Recover earlier work and maintain useful memory

**Why / when:** Continue a decision or correction without retelling the entire project history.

**Steps:** **REPOSITORY WORKING FRONTIER → CONVERSATION CONTINUITY → FIND RELEVANT CONTEXT**. Describe the task, review the excerpts, then **COPY FOR CHAT** into that project's chat. Earlier chats are optional for a new project. **MEMORY ENGINE** choices are installed through the save/deploy route. Requested rotation now appears as exact episodic/archive changes in **DEPLOY SHIELD** review; Cancel preserves both files, and **Restore deployment files** restores their reviewed prior bytes. The archive is written first, both files have pending recovery payloads, and the native checkpoint lock coordinates writers. A busy lock or native pending transaction stops apply. Do not delete a lock or recovery folder to bypass refusal: after a forcibly terminated process, ask the assistant to verify the owning process and receipt before recovery. Ask the connected AI to inspect memory health and record only a meaningful verified decision or handoff through the supported memory tool. Review corrections and promotion rather than storing entire chats.

**Success:** The answer uses the correct, current decision and names its evidence; missing evidence is admitted. **Scope:** Three project memory tiers are separate from three optional workstation tiers. Conversation sampling reads eligible exact-project evidence without changing the original chats. **Undo:** Discard a sampled packet; it has not become memory. Durable memory corrections need their reviewed lifecycle/receipt path, currently an assisted operation rather than a complete frontend editor. Never erase memory folders as a reset.

### 7. Keep the current task clear

**Why / when:** Preserve today's goal, evidence, blockers and next step when stopping or handing work to another session.

**Steps:** **ADVANCED → REPOSITORY WORKING FRONTIER → REFRESH**. Have the assistant prepare the structured change if needed. Use **PREVIEW EDIT**, **PREVIEW EXPIRE**, or **PREVIEW CLEAR**, review scope and changes, acknowledge the exact preview, then **APPLY ACKNOWLEDGED PREVIEW**. **PROPOSE CHECKPOINT** prepares a reviewed proposal; it is not automatic promotion.

**Success:** Refresh shows the intended current task without a recovery lock or conflict with the task ledger. **Scope:** Temporary project working state, separate from durable memory. **Undo:** Enter the ready transaction receipt and use **REVERSE RECEIPT**; changed files cause refusal. The Windows fallback does not offer every working-state operation.

### 8. Control helper agents and shared workstation context

**Why / when:** Give a helper only the context needed, or reuse a reviewed machine/workflow preference without importing another project's facts.

**Steps:** **ADVANCED → PER-AGENT LAUNCH FRONTIER**: enter the bounded task, evidence and next actions; leave fork context at **none** unless recent turns are needed; click **PREVIEW MANIFEST**. Ask the host assistant to use the reviewed manifest when it actually spawns a helper. Full-history context needs its own cost preview and explicit approval. In **GLOBAL SYSTEM CONTEXT**, choose off, on demand, or session bootstrap; save/deploy and check the resulting project policy. Workstation memory also requires the separate **MEMORY ENGINE** opt-in.

**Success:** Actual helper launch matches the agreed context; only relevant typed workstation records are returned. **Scope:** Launch preview spawns nothing and writes no memory. AnisGuard cannot intercept every host agent launch or force every startup call. **Undo:** Discard a preview; ask the host to stop an actual helper. Change/reapply shared-context policy to stop retrieval; disabling it does not delete shared memory.

### 9. Guide agents and keep project content in bounds

**Why / when:** Make project rules explicit and reduce irrelevant indexing without removing user work.

**Steps:** Review **PROJECT FILE SCANNER & EXCLUSIONS**, **IDENTITY FIREWALL**, and optional Claude boundary choices; save and deploy only to the selected project. For Antigravity tool approval, use **ANTIGRAVITY OWNER-CONTROL HOOK → PREVIEW → APPLY**, then reopen and test a harmless approval request. The optional checkpoint interval requests progress summaries; it is not a work timer. Use **SCAN CATALOGUE** to inspect existing skills, agents and plugins before asking for a specific capability.

**Success:** Managed instructions and exclusions are present, the client demonstrably follows the relevant control, and existing instructions remain intact. **Scope:** Project contracts and supported client hooks; catalogue inspection is read-only. **Undo:** Hook **PREVIEW + REVERSE** uses its receipt. Other file changes require their own recovery. Catalogue scanning does not install, migrate or remove capabilities. Locked native poison checks are invariants, not editable security levels or a universal injection defense.

### 10. Adjust editor activity, autocomplete and telemetry

**Why / when:** Change unsolicited suggestions, reduce unnecessary indexing/watchers, or apply supported telemetry preferences.

**Steps:** **ADVANCED → VS CODE OPTIMIZER**: inspect indexing, watcher, symlink, telemetry and **Manual completions only** choices; check the top autocomplete control; then **OPTIMIZE VS CODE**. Review the log's exact profile paths. This action applies current optimizer choices and may affect multiple installed profiles. Test suggestions and project search in the real editor afterward. **ANTIGRAVITY CONFIG** saves AI-credit, browser-script and optional global-instruction intent with **SAVE CHOICES**, then changes the user profile only through **APPLY SAVED ANTIGRAVITY SETTINGS** and its explicit confirmation. A successful file write still reports the running client as untested.

**Success:** The chosen profile settings are written and the client behaves accordingly. **Scope:** Client/user profiles, not merely the selected project. AnisGuard settings cannot prove all extensions stopped sending telemetry. Antigravity's project search/instruction discovery has distinct handling; do not infer every indexing toggle behaves identically across clients. **Undo:** **UNDO LAST ACTION** reverses the last eligible verified file operation; examine the log and repeat only for the intended receipts. Turning a preference off does not necessarily recover the original custom value.

The Python optimizer now reports fully applied, partial or not-applied outcomes with exact written/skipped profile paths; zero writes or unreadable profiles no longer count as complete success. Twelve focused backend tests passed. Actual autocomplete in modern installed editors remains unverified; this repair does not replace the existing Copilot setting keys. If continuous rewriting is already running, disabling its saved preference requires a backend restart to stop that Python watcher.

### 11. Understand retrieval, context reports and the project map

**Why / when:** Check why evidence was found, whether context is growing, or which files belong to this project.

**Steps:** Ask the connected AI one focused project question; inspect returned sources. **BM25 RAG ENGINE → REFRESH** inspects the direct/associated retrieval state. **RETRIEVAL SHAPING** reports built-in separation of compact static rules and changing evidence as status, not fake switches. Refresh context health to inspect available local evidence. **PROJECT MAP → REFRESH MAP** loads a bounded file map; filter it as needed. **? HELP** opens the common explanations and research references.

**Success:** Sources answer the question, usage labels state what was measured, and the map names the intended folder. **Scope:** Local retrieval and metadata reports. File counts, association activity, cached tokens and active chat size are different measurements. Project Map reads metadata, not an architectural dependency graph; its PowerShell fallback is unavailable. **Undo:** Close or refresh read-only reports; no rollback is needed. Improving relevance requires a useful-answer test, not merely making the packet smaller.

### 12. Choose background automation deliberately

**Why / when:** Apply the chosen deployment to newly detected project folders under an approved parent without repeating manual setup.

**Steps:** **PROJECT FILE SCANNER & EXCLUSIONS → Auto-shield new project folders**, save, then review deployment against the approved parent. The preview shows immediate checked repositories separately from the hourly OnlyNew parent discovery, which can include future projects. Read its settings, source hashes, prior schedule and expiry before applying. Save Choices alone never changes an installed schedule. **Continuously reapply settings (advanced)** uses a separate applied policy; use **Review Live Change**, **Stop Live Enforcement** and **Refresh Live Status** to control or inspect it. Saving an off preference does not stop an already running worker.

**Success:** Read file/index/scheduler outcomes separately, then check the actual timer/task. Installed jobs retain immutable reviewed settings and workflow until another explicit apply. Unknown same-name tasks/units or cron tags are preserved and refused. An interrupted transition retains its recovery receipt and can require inspection. Source tests use inert transports; real Windows permissions and operating-system behavior still need acceptance. **Scope:** AutoShield reaches future verified projects under the reviewed parent while the panel is closed. Python live enforcement belongs to its app process; Windows fallback reports it unavailable. **Undo:** Keep the deployment receipt. **Review Schedule Restoration** performs a separate original-state review and restore, including after file-only restoration. It cannot undo work already performed by a job. Turning off a saved checkbox alone does not stop a task.

### 13. Stop managed behavior or recover a change

**Why / when:** Stop AnisGuard activity promptly, or restore one known previous setting after an unwanted change.

**Steps:** **ADVANCED → PANIC DEACTIVATE** first streams a preview. Check every listed project and the separately disclosed scheduler changes before confirming that exact preview. It covers instruction files and AnisGuard's servers and hooks for Antigravity, Codex and Claude Code in those projects. A server that AnisGuard cannot prove is its own is left in place, so check the preview if you connected one by hand. Bindings in your user profile, such as `~/.codex/config.toml`, are not changed and have their own undo. Changed files require a new preview. Keep the receipt directory printed in the apply log. For an ordinary reversible edit, ask the assistant to identify the latest eligible receipt, then choose **UNDO LAST ACTION** and inspect its log; working-frontier and hook operations use their dedicated receipt controls.

**Success:** The log reports actual file/scheduler outcomes and separate recovery receipts; verify the real background task afterward. **Scope:** The file target includes its detected projects/worktrees. Scheduler disable uses proven current-user ownership and may affect a different parent; read that actual scope before confirming. Unknown ownership, source drift or stale review refuses before file writes. User-host bindings, memory and loaded clients remain separate; restart an open client to drop its connection. **Undo:** Ask the assistant to review the exact file receipt and then apply that original review. File reversal preserves displaced bytes and does not restart schedules. Pending or unknown scheduler transitions require inspection. Use the separately named scheduler receipt and its actual root for schedule restoration. Never clear `.agents`, chats or recovery material to resolve a refusal.

CLI recovery also requires the retained original review. Choose a fresh private
plan filename under `~/.anisguard/scheduler-reviews-v1/` (a new 32-hex filename
ending in `.json`; on Windows, under the equivalent current-user profile).
For file recovery, Bash uses `Remove-Shield.sh -t TARGET -R RECEIPT -d
--plan-file PLAN`; apply with the same target, receipt and plan plus `-p ID`,
omitting `-d`. PowerShell uses `-TargetDirectory`, `-ReverseReceipt`, `-DryRun`,
`-PlanFile`, then the same original plan with `-ExpectedPreviewId ID` and no
`-DryRun`. Read the issued ID; do not generate a new preview during apply.
Scheduler recovery uses `Enable-AutoShield.sh -t SCHEDULE_ROOT --reverse
SCHEDULER_RECEIPT --plan-file PLAN`, then the same plan with `--apply ID`;
PowerShell uses `-TargetDirectory`, `-ReverseReceipt`, `-PlanFile` and
`-ExpectedPreviewId`. Reviews expire after ten minutes; keep recovery receipts.

## Evidence and remaining developer work

**Verified in this tranche:** The already-running exact-repository MCP used by the active chat responded with `generated_from_capability_ledger@2026-09-07.t606.4`; it remains old-process evidence, not proof that the replaced binary was loaded. The rebuilt local Linux/Windows artifacts carry `generated_from_capability_ledger@2026-09-11.t707.4`, and the Linux binary passed isolated native protocol checks. The Linux rendered gate passed **51 Playwright checks**, including preference-only Save, the separately confirmed Antigravity user-profile action, Guided progression, context copying, failed/serialized saves, deactivation, radar and Advanced controls. The full Python suite passed **1,142 tests**; PowerShell fallback passed **70 integration checks**; Windows package smoke passed **129 checks**; and the Linux package contained **47 required files** and installed idempotently. **13 HTTP deactivation tests**, **12 Python optimizer tests**, and **55 copied-remover checks** remain part of that source evidence. ESLint, formatting, source analysis, metadata, package privacy and diff checks passed. These are separate process, source, protocol, rendered and package checks, not target-Windows or fresh-client acceptance.

**Source-traced:** The process mappings above follow the current UI, Python, PowerShell and named consumers. They were not exercised against the user's installed editor profiles or another PC during this documentation pass. Earlier accepted behavior is recorded in the ledger and delivery evidence.

**Pending:** Target Windows installation, fresh-client loading from the latest package, real editor behavior, actual scheduler/process state, restart behavior, and useful recall still need their actual acceptance evidence. Broader phase acceptance is recorded separately in the delivery evidence. Linux Playwright and PowerShell running on Linux do not substitute for a native Windows check. This guide does not mark the family build finished.

The following is a process-gap map, not a replacement for ledger task ownership. Named owners denote the current implementation responsibility.

| Priority / owner | Gap and required result | Exact source entry points |
| --- | --- | --- |
| P0 / Guided root agent | Verified in the 51-test Linux rendered gate: project/app discovery, one next action, optional copyable context and stale-response refusal. Complete project review/apply remains separate. | [app.js](../ui/app.js): `selectGuidedWorkspace`, `refreshGuidedHealth`, `populateGuidedClients`, `previewGuidedClientLaunch`, `sampleGuidedConversationContext`; [guided_journey.py](../anisguard/platform/guided_journey.py): `available_launch_options` |
| P0 / workspace settings implementation, T707 | Linux and PowerShell temporary-repository tests prove A/B applied-setting isolation, mixed-key preservation and no hidden `.vscode/settings.json` mutation. `SAVE CHOICES` is preference-only on both backends; Antigravity user-profile writes require a separate confirmed action and retain per-file recovery. The combined panel preview, exact-byte apply and drift-safe text-file restoration are implemented on both backends. Saved/applied local retrieval readback and Linux worker startup evidence are now wired into the panel; reviewed memory rotation is included in that file receipt. Scheduler/index recovery and complete client-loaded acceptance remain open. Runtime-adapter receipts are verified in source tests. | [server.py](../server.py): `handle_api_save_config`, `handle_api_apply_antigravity_preferences`, `handle_api_deployment_plan`; [server.ps1](../server.ps1): `/api/deployment-plan`; [deployment_transaction.py](../anisguard/platform/deployment_transaction.py); [deployment_transaction.ps1](../scripts/deployment_transaction.ps1) |
| P0 / recovery implementation, T707 | Runtime connection preview/apply binds the complete selected set to exact file states and source. Reviewed receipt restoration preserves prior bindings and displaced bytes; corruption, drift and missing receipts fail closed. Both HTTP backends are tested; fresh-client and native Windows behavior acceptance remain separate. | [runtime_resolver.py](../anisguard/platform/runtime_resolver.py): `preview`, `apply`, `reverse`; [server.py](../server.py): `handle_api_runtime_adapter`; [server.ps1](../server.ps1): `Invoke-AnisGuardRuntimeAdapter` |
| P0 / deactivation and scheduler recovery, T707 | Current source retains original private reviews, proves ownership, links separate file/scheduler receipts and refuses drift or unknown transitions. Inert transport and HTTP tests cover these paths; actual OS and loaded-client acceptance remain open. | [server.py](../server.py): `handle_api_remove`; [Remove-Shield.sh](../scripts/linux/Remove-Shield.sh); [Remove-Shield.ps1](../scripts/windows/Remove-Shield.ps1); [scheduler_transaction.py](../anisguard/platform/scheduler_transaction.py); [scheduler_transaction.ps1](../scripts/scheduler_transaction.ps1). Use retained plans and exact issued IDs as described above. |
| P1 / autocomplete agent; then T707 optimizer review | Python outcomes verified by 12 focused tests; frontend draft/restore and status passed in the rendered gate. Wider profile scope, fixed settings and modern client behavior still need review. | [app.js](../ui/app.js): `checkStatus`, optimizer handler; [settings_optimizer.py](../anisguard/platform/settings_optimizer.py): `apply_vscode_optimizations`; [server.py](../server.py): `handle_api_optimize_vscode` |
| P1 / continuity and controls, T708 | Score correct current decisions, stale intrusions and missing-evidence honesty; keep preserved package/recovery output from competing with canonical source. | [conversation_insights.py](../conversation_insights.py); [gem-core.cpp](../gem-core.cpp); [guided_journey.py](../anisguard/platform/guided_journey.py): `build_health_report` |
| P1 / automation and lifecycle review, T707–T708 | Report scheduler/process state truthfully; make unsupported Windows/frontend operations explicit. | [server.py](../server.py): `_sync_auto_shield`, startup live-enforcement branch; [Enable-AutoShield.sh](../scripts/linux/Enable-AutoShield.sh); [Enable-AutoShield.ps1](../scripts/windows/Enable-AutoShield.ps1); [working_set.py](../working_set.py); [memory_lifecycle.py](../memory_lifecycle.py) |
| P1 / delivery, T709–T710 | Include the final guide/runbook in a verified dated artifact and accept install, fresh-client work, reopen and reverse on the target PC. | [scripts/package_release.py](../scripts/package_release.py); [Setup-AnisGuard.ps1](../scripts/windows/Setup-AnisGuard.ps1); [Windows runbook](WINDOWS_AI_UPGRADE_RUNBOOK.md) |

Container/server distribution and selective capability migration have no accepted novice process here. Existing skills, agents, plugins and preserved historical material remain available for deliberate review rather than automatic relocation.
