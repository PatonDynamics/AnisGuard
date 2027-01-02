ANISGUARD RELEASE - READ THIS FIRST
===================================

CURRENT CAPABILITY CONTRACT
  capability_ledger.json is the structured registry.
  docs/ANISGUARD_CAPABILITIES.md is its generated human-readable view.
  Historical plans and readiness scores do not override those files.

Use the package for the target operating system:
  AnisGuard-Windows.zip
  AnisGuard-Linux.tar.gz

ON THE WINDOWS PC
1. Verify the dated candidate ZIP against its adjacent SHA256SUMS.txt.
2. Run WINDOWS_AI_INVENTORY_PROMPT.txt before an upgrade.
3. Close AI clients normally, then right-click the ZIP and choose Extract All.
4. Open AnisGuard-Release and double-click Setup-AnisGuard.bat.
5. After setup, use only the single AnisGuard Desktop or Start Menu shortcut.

CODEX TOKEN/CONTEXT READOUT
  In the full control surface, select the exact repository and refresh its
  context health. If a local Codex session for that exact repository exposes usage
  events, CODEX CONTEXT shows latest active tokens / reported model window.
  Open Exact health evidence for cumulative input/output/cache and compaction
  counters. These are provider-reported session events, not a bill or proof of
  token savings. Missing or unsupported evidence stays NOT OBSERVED.

The installer safely moves the previous app install to a recovery backup before
replacing it. It does NOT delete projects, schoolwork, Documents, or Downloads.

Do not run routine project repair as part of an app upgrade. Old app copies and
project modules are different operations. Use the packaged AI prompts to inspect
exact paths first; Repair-Shield.ps1 remains report-only by default.

For the complete Windows installation and recovery instructions, open:
  docs\WINDOWS_INSTALL_GUIDE.md

OPTIONAL LOCAL ACCEPTANCE REPORT (when Python is already installed)
  python scripts\local_acceptance.py --native-probe --strict
This reports local machine/config/native-MCP evidence only. It does not prove
that an IDE loaded AnisGuard; open a fresh trusted client for that final check.
Strict mode rejects stale native 1.7/schema-1 artifacts and requires native
1.11.2, schema 2, the 3 + 3 tiers, typed global context, tier filters, provenance, scope rejection,
and the HeLa H2 generated-state lifecycle/consolidation boundary. H2 uses a V2
sidecar so an older process cannot silently discard lifecycle receipts. It can
retire only eligible generated association nodes after explicit review; it does
not delete source or memory text. The default long-rotation policy uses 180/60
days for repository evidence, 365/90 for episodic evidence, and protects
durable memory types. Hub consolidation is candidate-only until explicit
review; approved promotion is SHA-256 receipted and reverses only without
drift. Fresh-client and real-Windows behavior remain separate acceptance checks.
Workflow profiles also select the native HeLa process boundary: Minimal is off,
Focused is read-only, and Balanced through Research learn by default. Explicit
query retrieval modes cannot override an off process, and a changed process mode
requires a fresh client before it is loaded.
Native 1.11 also keeps checkpoint confirmations bound to the live global-memory,
HeLa, retention and repository context, and excludes exact release-package
directories from fresh and preexisting indexes. Native 1.11 adds
explicit-gap-v1: preliminary retrieval stops by default, and
one extra exact-scope branch opens only when the caller supplies the returned
preliminary marker, parent question, missing query, reason, and cycle ordinal
together. It does not infer semantic sufficiency, persist query text, promote
memory, or enforce cross-call sequence state. Its numerical caps remain
provisional pending real-task calibration.

RELEVANCE GOLD SET — CURRENT MEASUREMENT, FUTURE CONTROLLER BOUNDARY
The evidence allowance controls how much local evidence may be returned, not
which evidence matters. evaluation/relevance_gold_v1.json contains synthetic
tasks for lexical misses, multi-hop and long-context evidence,
historical/current conflicts, HeLa association, scope rejection, and future
conversation-aware behavior. scripts/evaluate_anisguard.py executes only the
currently available native subset and emits aggregate/task-ID results. The
current runtime does not automatically infer a user persona, parse raw chat
archives, adapt response depth per turn, or promote memory. Those cases remain
explicit controller-only contracts until a later implementation and fresh
client acceptance prove them.

CAPABILITY CATALOGUE
The read-only catalogue separates active repository sources, configured user
items, installed third-party packages, client-bundled capabilities, catalogue
caches, staging, dormant items, preserved history, incompatible layouts,
unknowns, and duplicate candidates across fixed client/profile roots. It shows
declared versions and bounded provenance without loading capability bodies.
Python and PowerShell use the packaged plugin_context_contract.json; client-
loaded state remains a separate field.

PER-AGENT LAUNCH FRONTIER
The launch panel is preview-only. Every generated manifest contains an explicit
fork_turns value: none by default, a bounded positive count for recent mode, or
all only after the owner reviews the context-cost preview and explicitly
approves that exact manifest ID. Each manifest is scoped to one repository and carries a temporary
goal/evidence/next-action frontier. It does not spawn an agent, persist a fourth
memory tier, or promote launch state automatically. Repository memory remains
core, episodic, and archival; shared global launch context is limited to system
and workflow context. Workflow depth and evidence allowance do not change fork
context. AnisGuard cannot intercept Codex spawn_agent calls, so host use remains
instruction-guided and requires fresh-client acceptance.

GLOBAL SYSTEM/WORKFLOW CONTEXT
The generated three-state selector supports off, on demand, and session
bootstrap. Off makes the native reader refuse global-context retrieval. On
demand requires an explicit bounded query. Session bootstrap allows
begin_session to return one bounded orientation packet, but only when the host
actually invokes it. Native filtering returns active typed system_workflow
records only; legacy untyped notes, inactive records, repository facts, raw
chats, secrets, and unreviewed claims stay excluded without deletion. Saving a
preference is not deployment, native-process proof, protocol proof, or
fresh-client acceptance. AnisGuard cannot force host session calls or intercept
Codex spawn_agent.

AUXILIARY WORKING SET — T301/T303/T305 REVIEW SURFACES
working_set.py provides the generated schema and explicit Python transaction
surface for one repository task. State lives under .agents/working, not
.agents/memory, and expires after a bounded TTL. Preview writes nothing. Update,
explicit expiry, and clear require the exact preview ID; clear also requires its
displayed owner confirmation. Mutations write a pending hash receipt before
atomic replacement, verify the post-state, refuse drift, and preserve displaced
bytes on reverse.
conversation_insights.py keeps the explicitly reviewed candidate transaction
and also discovers and samples actual Codex and Antigravity conversations only
when their client metadata resolves to the exact repository. It selects bounded
user requests and final assistant outcomes, excludes instruction/reasoning/tool
traffic, redacts credential-like values, and never changes source chats or
writes memory. The Python backend and T305 working-frontier UI expose an
explicit find-and-copy bridge. Native begin_session uses the same packaged
Python sampler, accepting an optional current_request and returning selected
sections with provenance under conversation_context. Missing Python/runtime
support is reported as unavailable rather than simulated. The PowerShell HTTP
fallback still reports this transaction consumer unavailable. Reviewed
candidate promotion, automatic memory promotion, and scheduling remain
separate and non-automatic.

REVIEWED MEMORY LIFECYCLE — T304 SOURCE TOOL
memory_lifecycle.py provides explicit inspect, preview, apply, and reverse
transactions for contradiction, supersession, expiry, staleness, and archive
movement. It moves exact records only through the declared existing archive
routes, preserving the record body and staging exact recovery payloads plus a
pending hash receipt before any active copy is removed. Contradiction and
supersession require an active replacement record. Shared-global transitions
require a separately supplied root, typed system_workflow records, and the exact
owner scope attestation; repository approval never implies a global write. The
librarian is report-only and cannot silently compact, deduplicate, tag, or
archive memory. There is no durable-lifecycle frontend, PowerShell fallback,
native MCP mutation method, automatic promotion, or scheduled apply; those
boundaries remain visible for T608.

OPTIONAL ANTIGRAVITY OWNER-CONTROL HOOK
After scanning, use the separate hook panel to preview the exact selected
repositories. Apply merges only AnisGuard's named managed entry into
.agents/hooks.json, preserves every other hook, and writes exact SHA-256
recovery receipts. Writes, commands, persistent tasks, and delegated agents
force owner review even when permission was cached. The optional checkpoint
interval injects a non-terminating progress reminder after that many
Antigravity PostInvocation events; it is not a tool-call/model-call count,
hard cap, or permission grant. Reverse first checks for drift and restores the
exact previous bytes. No hook is enabled automatically, the handler never
reads transcriptPath, and a fresh Antigravity session is still required to
prove client loading and visible behavior. This is not prompt stripping or a
proxy for Google's service.

ON LINUX
1. Extract AnisGuard-Linux.tar.gz.
2. Open the extracted AnisGuard-Release folder.
3. Run: bash Setup-AnisGuard.sh
4. Open AnisGuard from the applications menu.

For the complete Linux instructions, open:
  docs/LINUX_INSTALL_GUIDE.md
