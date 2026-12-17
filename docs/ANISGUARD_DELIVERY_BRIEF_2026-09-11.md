# AnisGuard family delivery brief — 11 September 2026

This is the owner's delivery brief and acceptance design, not another task-state registry. Current task state and ordering live in `capability_ledger.json` under `completion_programme`. Read this brief to understand the outcome; use that programme to resume work. Target: a usable family build by 18 September 2026 AEST, subject to the explicit acceptance gates below. Do not report completion merely because the deadline arrives.

## The product we are finishing

AnisGuard is the developer's local control layer for the AI workspace: it helps preserve the project thread, select relevant evidence, guide agent work, reduce unnecessary local context and background activity, apply supported privacy settings, and recover safely from changes. Its control panel must make those capabilities understandable. It must remain useful when the panel is closed; each process-dependent feature must state its actual lifecycle.

The owner wants both economical routine work and deep exploration. Token minimization is a selectable need, not permission to cripple reasoning, remove capabilities, suppress useful context, or insert arbitrary stop timers. Astra/Ultra can perform the engineering, but neither a model label nor a passing source test proves a usable product.

The recorded origin includes the owner's reported concern around 9 May 2026 about loss of useful exploration and continuity. That is historical user testimony; Git begins on 29 June with an already-named V6. See `ANISGUARD_ORIGINAL_DESIGN_CHRONOLOGY.md` for those separate evidence classes.

## Corrected product and lifecycle boundaries

The 11 September owner correction supersedes any document that blends these surfaces:

| Surface | Product identity | Preservation and cleanup rule |
| --- | --- | --- |
| Personal Linux/developer build | The canonical AnisGuard source used on this workstation to build and prove the product. Native-window and browser-fallback launch modes serve the same local UI; they are not separate product editions. | Personal settings stay local and are never packaged as defaults. Preserve the dirty source and recovery evidence. |
| Linux and Windows distributions | The same AnisGuard features and contracts, implemented through explicit platform adapters and shipped without the owner's personal state. | Preserve user settings, memory, conversations and receipts. An ownership-proven obsolete AnisGuard installation, archive or module may be removed after the replacement is verified; old application binaries are not permanent user data. |
| AI-assisted Antigravity upgrade | Maintenance of the external Antigravity application, optionally using AnisGuard evidence and recovery controls. It is not an AnisGuard installer or product edition. | Preserve Antigravity chats, configuration and launcher state before mutation. Retain an old Antigravity application version only through rollback acceptance, then allow explicit cleanup of the exact obsolete application binaries while keeping user data and receipts. |
| Public/online delivery | A reviewed GitHub source/release lane with CI, dated Linux/Windows artifacts and installation evidence. | This does not imply a hosted AnisGuard service. A hosted product would require a separate owner decision and security design. |

Do not transfer a preservation rule from one row into another without naming the target product and owned state. This was the source of the Windows-guide conflict: a conservative external-application upgrade rule was treated as if every old AnisGuard binary and ZIP had to be retained indefinitely.

## One understandable system

| What the developer needs | Existing capabilities to preserve | Real control and boundary |
| --- | --- | --- |
| Work on the right project | S01, S02, S04, S09 | Exact folder selection; client-specific instructions, ignore rules and MCP binding; one repository per native process. |
| Remember useful decisions | S05, S06, R01, R08, N03 | Three repository memory tiers, separately reviewed typed workstation context, associative links, current work, correction and recovery. |
| Give the AI enough relevant evidence | S07, S08, R02, S14 | Local packet size, source/tier selection, retrieval mode, decomposition and explicit unresolved-gap requests. Quality must be tested independently from quantity. |
| Guide how agents work | S03, S15, N02, N04, N06, R12 | Workflow presets, scoped instructions, skills and agents, bounded delegated context, supported permission/hook controls. Some are instructions to the host, not universal enforcement. |
| Reduce unnecessary editor activity and telemetry | S10 | Supported telemetry, autocomplete, indexing, watcher and discovery settings. Scope must follow the client's actual supported setting, with a separate user-wide preview where necessary. |
| Understand and operate the system | S13, R03–R07, R11 | Guided/Advanced views of the same app, project map, explicit client launch, health, teaching text and research attribution. |
| Apply changes safely and verify them | S11, S12, R09, N01, N05 | Explicit automation, backup, managed merge/detach, receipts, drift refusal, reverse, upgrade and meaningful validation. |

This accounts for every retained capability family; R10 is the future container/server distribution. X01–X08 record already-retired destructive or unsupported approaches, not permission to delete their recovery evidence. Capability-level availability and platform gaps remain in the canonical ledger.

## The user journey and control contract

The default journey must be: **choose one workspace → choose a work style → review exact changes → apply → open the AI → verify → adjust when needed**. The selected workspace remains visible through every step. Advanced controls remain reachable.

Each control must answer six questions beside the action: what it does; why/when to use it; which workspace or client it affects; whether it is saved or actually applied; whether a fresh process is needed; and how to reverse it. Do not require the novice to decode internal module names, provenance strings or MCP terminology to make an ordinary choice.

Workspace-capable controls should read and write the selected repository's state. User-wide defaults are explicit templates, not proof of a repository's active state. Client-wide controls must be clearly separated and must not ride silently inside a routine repository save. Do not simulate workspace support for an application-only setting. VS Code documents `telemetry.telemetryLevel` as a user setting and warns that extensions may have independent telemetry: <https://code.visualstudio.com/docs/configure/telemetry>. General settings scope: <https://code.visualstudio.com/docs/configure/settings>.

The application needs three distinct observations: **saved intent**, **applied files**, and **running client**. Failed save or failed apply cannot print success. Reopening, switching from workspace A to B, and restarting the AI must preserve that distinction.

### One control surface, truthful affordances

Guided is not accepted as a second, incomplete control plane. While it lacks review, apply and verification, it must not be presented as a complete product path. T707 must resolve one explicit choice: remove Guided from default navigation and teach through the outcome-grouped main surface, or rebuild it only as a complete projection of the same controls, state and transactions. Do not continue maintaining two paths that save or explain different results.

A checkbox, toggle, slider or selector means the developer can change a supported option. **Owner correction, 17 September:** mandatory backend rules do not need standalone frontend cards, locked controls or always-on labels. Keep that machinery in the backend; show diagnostics only when they help the user understand an outcome or resolve a problem. This supersedes the earlier instruction to replace invariant checkboxes with status text. Disabled checkboxes must not substitute for implementing a useful supported choice. Unavailable platform behavior must still be disclosed where it affects an action. Duplicate aliases and inaccurate module counters have no product value.

Preserve the established visual design and real developer choices. Offer sensible defaults for download-and-use operation, with meaningful advanced adjustments in the same coherent interface. Trace an apparent limitation to its actual consumer before disabling or removing a control. Distinguish retrieval evidence quantity from BM25 ranking parameters, and explain whether a change affects this workspace immediately, needs an explicit apply, or requires a fresh client process. Shared workstation context, app-wide default templates and the selected workspace's own memory must not be presented as one undifferentiated global scope.

After the agreed stability steps, explicitly report the bounded stopping point and remaining acceptance limits, then undertake the owner's function-by-function walkthrough before broad refinement. For each function, examine its purpose, when it helps or hinders, the real UI-to-backend path on Linux and Windows, scope and lifecycle, and useful backend options not yet exposed. Passing tests or finishing a task number does not establish usability. This correction authorizes the review direction, not an unsolicited visual redesign or capability removal.

### Slider intent, dynamic retrieval and public release — owner clarification, 17 September

The owner intends useful adjustment for the current work or conversation, not a decorative slider or a permanently fixed substitute for adaptive behavior. Keep three mechanisms distinct: workflow exploration depth, retrieved evidence quantity, and BM25 ranking parameters. Fixed ranking coefficients do not imply fixed query results or forbid adaptive evidence selection. Evaluate specialist ranking controls on usefulness and retrieval-quality evidence; neither hardcoding today nor a historical UI label is a decision to make them permanently unavailable.

Historical source establishes the mismatch: commit `ad7796b` (5 July) described the context slider in terms of conversation history, verbosity and even full chain-of-thought, while `mcp_server.py::parse_and_aggregate_context` mapped its percentage to 1, 2, 3 or 5 Tier-1 evidence blocks. The descriptions are historical claims, not supported capabilities or proof of provider token savings. The current native slider bounds evidence packets; workflow depth is a separate control. T708's Auto/user-pinned evidence policy and gap-driven expansion still require implementation and acceptance; do not call the intended conversation-adaptive experience complete because the existing sliders or associative retrieval work.

Finish and accept the canonical personal build here first. Derive the public GitHub release and CI/CD artifacts from that same accepted source, excluding personal configuration, paths, private history and references to the owner's specific workspace. Preserve generic workspace selection and repository isolation as product features. Do not revive separate feature-divergent personal/public codebases or copy private state into a public artifact. Public delivery and Super Pleb synchronization remain subsequent milestones.

Use AnisGuard and Codex memory together as bounded continuity evidence, checked against repository source and current owner instructions. They are separate stores, not an automatically synchronized combined memory. Record decisions compactly with evidence; do not merge raw conversations or propagate repository facts into shared global memory.

## Teaching token and context controls

| Situation | First control to inspect | What it can change | What must still be checked |
| --- | --- | --- | --- |
| A small task causes broad exploration | Workflow depth; task-specific instructions; delegated context | Requested breadth, retrieval/gap allowance and response detail | The host follows guidance; this is not a provider spending cap. |
| Retrieved packets are large | Local evidence allowance | Native retrieval bytes and candidate breadth | Smaller packets still contain the required evidence. |
| Retrieval returns irrelevant history | Scope, source eligibility, corrected decisions, relevance | Which evidence is eligible and ranked | Increasing or shrinking the packet alone cannot repair ranking. |
| Many skills/tools crowd orientation | Selective discovery and the client tool catalogue | Material made available to the host | Preserve capability reachability; avoid loading all skill bodies. |
| The chat repeatedly loses the thread | Current work, sourced decisions, contradictions, host context usage | Recoverable continuity and clear restart state | A new chat recalls the latest decision and abstains when evidence is absent. |
| Editor CPU or background AI work is high | Watchers, indexing, autocomplete, process lifecycle | Supported local background work | Measure the real process; do not replace useful behavior with arbitrary timeouts. |

The previous session's 97.8% cached input share describes reused provider input, not AnisGuard memory quality, retrieval frequency, money saved, or correct recall. A cache can efficiently repeat irrelevant context. Report cumulative input, cached input, output/reasoning and active-window figures separately when the client exposes them. Model/effort choices belong to the AI client unless a supported adapter explicitly controls them.

## Adaptive evidence and continuity direction

The next context controller should use the existing packet sizes as user-visible ceilings, not one fixed amount for every request:

1. **Auto** classifies a task as no retrieval, small, standard, deep or forensic, then starts at the smallest plausible tier. The developer can pin any tier or request exact limits.
2. Direct canonical-source BM25 runs first. Generated packages, recovery copies and foreign scope are ineligible. HeLa association is a bounded second hop for an explicit relationship or unresolved multi-hop gap, not unconditional expansion.
3. A lightweight evidence check reports question coverage, authoritative-source presence, duplicate/stale intrusion and contradictions. It stops on sufficient evidence or expands one tier with a visible reason. This adapts the principles of Adaptive-RAG, CRAG, FLARE and Self-RAG without claiming that AnisGuard implements their trained models.
4. Conversation continuity has a separate user-controlled budget. Maintain an incremental exact-workspace catalogue from appended transcript bytes, then retrieve a small session capsule, task-level summaries, and exact sourced excerpts on demand. Do not reparse hundreds of megabytes or copy whole chats into a prompt. This adapts hierarchical-memory ideas from MemGPT and RAPTOR while keeping raw transcripts outside durable memory.
5. At a verified decision, fix, blocker or handoff, write one typed, evidenced checkpoint and report it in chat. Do not wait for the owner to rediscover the need for continuity, and do not turn raw conversations into an ever-growing `context.md`.
6. Every new supported-client chat, fresh client process or changed workspace starts with an exact-scope session gate: configured target, process, protocol, client-loaded tool call, provenance, memory health, applied/running preference match, and one small behaviour check. If the client cannot perform the gate, it stops before repository mutation or delegation and says which layer is missing.

Research basis: Adaptive-RAG (`arXiv:2403.14403`), Self-RAG (`arXiv:2310.11511`), CRAG (`arXiv:2401.15884`), FLARE (`arXiv:2305.06983`), RAPTOR (`arXiv:2401.18059`), HippoRAG (`arXiv:2405.14831`), MemGPT (`arXiv:2310.08560`) and LongLLMLingua (`arXiv:2310.06839`). These are design evidence, not implementation or performance proof for AnisGuard.

### Context selection and useful project guidance — owner correction, 23 September

The personal build must help a developer resume a project even when the prompt omits remembered background. For the exact active workspace, offer a short, sourced account of the current goal, latest applicable correction, verified progress, open choice and next check. When evidence supports it, suggest an optional improvement or overlooked next step; measure whether that suggestion helped. Abstain rather than invent project facts or present an old plan as current. This is a product behavior requirement, not a request to persist personal details about the owner.

Keep the existing evidence slider as a real user choice. Today's fixed packet bands and the smaller conversation bootstrap in Saver are implementation facts, not completion of its promised task-sensitive behavior. Auto should choose an initial evidence tier for the current question under a user-set ceiling, expand only for a stated evidence gap, and allow a user-pinned tier. Conversation continuity needs its own budget and selection decision. Show what was chosen and why, along with saved/applied/running state; packet bytes are secondary diagnostics, not a replacement for usefulness.

Select evidence by role, authority, freshness and relation to the current question rather than treating every Markdown file alike. Preserve large generated project panoramas as navigable snapshots with an outline and exact locators; ordinary implementation questions should prefer current source and reviewed decisions, with full panorama sections available on explicit request. Keep recovery material protected and outside ordinary retrieval. Use a small typed decision gate for keep, pointer, expand or abstain only after deterministic scope and provenance checks. Jev-style probabilistic judgments are a candidate to evaluate against a local baseline, not a dependency or proof of improved recall.

Jev is [TypeSafe's typed decision model](https://typesafe.ai/blog/introducing-system-one-models-and-jev), not a built-in Claude memory layer. The separate [Claude Code plugin](https://github.com/0x7067/claude-jev) shows prompt routing and keep/truncate/drop judgments. [Anthropic's context engineering guidance](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) supports lightweight pointers and just-in-time retrieval. These are method references; no external model call or third-party transcript transfer is implied.

Build in bounded gates: remove the current prompt from its own historical-chat packet; add source-role and snapshot fixtures without deleting files; replace repeated transcript rescans with an incremental exact-workspace catalogue and compact session receipt; add Auto and pinned evidence choices with visible gap expansion; then test project suggestions and the conversation-only corrected-decision task. Report mechanical health separately from measured decision usefulness. Record exact-match echo, corrected-decision recall, stale intrusion, answer use, suggestion usefulness, abstention, local time/bytes and observed provider usage. Keep T707's unaccepted settings/recovery gates visible while this owner-prioritized context work proceeds.

## Historical findings that determined the September sequence

On 11 September, the live exact-scope MCP was healthy and reported `generated_from_capability_ledger@2026-09-07.t606.4`. Current turn metadata identified `gpt-6-astra`, effort `ultra`. Saved application preference was Research/82 while repository and native process used Exploratory/70; both used evidence value 22. These are dated observations, not defaults to copy to another machine.

After the owner rebooted on 11 September, the six Codex-side native workers reduced to one `gem-core mcp` process using about 92 MiB RSS. A measured `begin_session` took 1.486 seconds on the warm local machine, read 169,026,381 transcript bytes from 24 sources, selected five sections in a 15,862-byte conversation packet, and returned 23,813 text characters (about 5,954 tokens by the deliberately rough four-characters-per-token estimate). One 16-KiB lexical query took 0.571 seconds and returned 16,295 characters (about 4,074 heuristic tokens). These local byte, latency and heuristic-token figures are not provider billing evidence. The cost shape justifies an incremental catalogue and compact session receipt.

A bounded one-pass audit of those 24 exact-workspace sources found eligible user sections matching context/token terms across 11 conversations, memory/continuity terms across 11, Windows/upgrade terms across 10, and Guided/UI terms across seven. Keyword matches are not independent defect counts, but they prove the concerns repeatedly appeared without becoming one stable product contract.

General checkbox persistence, slider autosave and deployment follow different paths. The save handler printed an applied heading even after failed persistence. Settings optimization targets user profiles and contains fixed choices beyond visible toggles; it needs a complete per-control scope/consumer review. Live enforcement is process-bound and does not dynamically reload its enable switch; Windows fallback parity must be established before advertising equivalent behavior.

Radar timing was used to stop work after roughly five seconds, while the canvas angle depended on callbacks and CSS had another clock. The correction must address visibility, loop ownership and cleanup. Test repeated view/open/close cycles and callback counts; do not infer a CPU improvement merely from the nominal frame rate.

Two live source queries returned packaged duplicate sources under `release-bundle/`. Those outputs must remain preserved but must not compete with canonical source during ordinary retrieval. Diagnose crawl eligibility and stale-index filtering before rebuilding or deleting anything.

At the September audit baseline, the old working frontier still directed T704 work after the ledger marked it complete. Its inspector correctly rejected that stale guidance. That reconciliation was subsequently completed and recorded; the 6 October inspection is aligned with no conflicting completed tasks. Preserve the historical finding without treating it as a pending cleanup or mechanically redoing completed work. Older T707 stop-before-T708 notes are superseded by the 23 September owner priority.

## October continuation and research boundary

The [6 October primary-source review](research/anisguard-hybrid-research-2026-10-06.json) supports continuing the existing context/memory architecture with bounded Auto or pinned selection, separately controlled conversation continuity, and centrally reviewed disjoint agent tasks. It does not establish measured provider savings, a release date, or acceptance of a new current-client integration. The catalogue source tranche is already sealed; reopen it only for a concrete failing case or changed requirement.

The owner's Codex/Antigravity committee request adds a local, exact-workspace MCP task/evidence exchange. Cooperative file claims prevent conflicting accepted claims within that exchange; they do not intercept arbitrary shell writes or authenticate a client label. Reported completion and caller-reviewed acceptance remain distinct. The host initiates tool calls; an installed config, protocol fixture or shared memory ping is not proof of automatic IDE messaging or idle polling. No Antigravity OAuth relay or separate model spending is part of this local route.

The ledger's current task remains the single execution authority. T708 proceeds first, with T707's unaccepted recovery/settings gates visible; real Windows upgrade and family acceptance remain T709/T710. The original 18 September allocation is historical and has elapsed. A new schedule requires a dated remaining-work estimate and actual host/target acceptance evidence, not another interpretation of the old notes.

## Sequential delivery gates

The ledger owns statuses. These are the exit criteria, not a second checklist of claimed completions.

1. **T705 — Groundwork and immediate truth/runtime fixes.** Preserve pre-existing work; register this brief; map all capability families and core research; correct misleading save status and radar lifecycle; reconcile stale working guidance. Verify the changed flows before moving on.
2. **T707 — Workspace settings.** Trace each editable control from UI through both backends and actual consumers. Separate repository settings, user templates, client-wide actions and process state. Prove A/B workspace isolation, save/reopen, restart requirements, failed saves, mixed user keys and drift-safe reversal. No unrelated user-profile setting changes during tests.
3. **T708 — Useful context and understandable effort controls.** Remove generated-output competition through eligibility/filtering; replace repeated full transcript parsing with an incremental exact-workspace catalogue and compact session receipt; implement Auto plus user-pinned evidence tiers and visible gap-driven expansion; and expose the above teaching contract. Pre-register one natural task whose required corrected decision exists only in reviewed conversation evidence. Use the same model, source snapshot and budget for host-only and assisted runs; score correct decision, wrong/stale intrusion, abstention, task completion, local latency/bytes and observed provider usage. Classify failure as indexing, retrieval, context selection or answer use. T606's broader matrix stays paused until the one-task design is valid and yields a reason to continue.
4. **T709 — Windows AnisGuard upgrade.** Complete `WINDOWS_AI_UPGRADE_RUNBOOK.md` with the exact candidate archive/hash, supported client and target paths. Inventory existing processes, bindings, schedules, shortcuts, configuration, memory and conversations; preserve exact user-state preimages; detach only ownership-proven stale runtime entries; stage and verify the new build; then offer explicit cleanup of the exact superseded AnisGuard installation, archive and owned modules. Never purge user containers or guess what is obsolete. Test first install, upgrade, cleanup, mixed state and interrupted recovery through the real installer path. Antigravity upgrade procedure remains a separate external-application workflow.
5. **T710 — Family acceptance and USB handoff.** Run one full phase gate, build new dated artifacts once, compare packaged hashes, verify the exact runbook and rollback instructions are inside, and make the preservation-safe USB transfer only to the owner's selected mounted target. On real Windows, prove installation, fresh-client scope, a useful recall task, adjustment/restart, reopen and reverse. Retain Linux parity and report unsupported client evidence honestly. Public release is a later decision.

Suggested allocation: day 1 groundwork; days 2–3 settings; day 4 useful context; day 5 upgrade; days 6–7 package and family acceptance. These are planning allocations, not promises that untested work is complete. Report a failed gate and its next concrete remedy promptly. Do not spend the week repeatedly auditing unchanged phases.

## Working agreement for this delivery

Keep one active task and one next experiment. Reuse measured evidence; read targeted source rather than dumping histories or every tool schema. Each agent gets an explicit `fork_turns: none` and a bounded repository task unless the owner authorizes more. Save concise decisions and source pointers, not raw conversations or tool output, into continuation artifacts. Meaningful mutations get preimages, pending receipts, atomic writes, post-hashes and recoverable reversal.

The child's computer remains an unknown environment until inventoried. Preparation is useful now; exact installation success cannot be established here. A draft runbook with missing release identity must never be handed over as an approved installer instruction. The completed handoff must let a novice ask their AI to execute a concrete process and receive a short pass/fail record without needing to understand the backend.

No established capability is removed by this brief. Guided visibility is not an established capability and remains unaccepted pending the one-surface T707 decision. Disabled checkbox affordances and duplicate aliases carry no preservation claim. No global settings, USB, package, remote, or user installation changes are authorized merely by recording this correction.

## 23 October owner direction: substantial delivery with one conductor

The owner authorizes Codex to conduct and Antigravity to implement the remaining
in-scope product work in substantial connected deliveries. The earlier six-file
boundary applied to one defect; it is not the product scope or a continuing file
limit. The old one-experiment cadence must not cause repeated tiny handoffs.
Keep one coherent priority and the complete parent outcome visible, implement
through actual entry points and consumers, and continue ready work between
milestones. The canonical `execution_path` below is held in the ledger, not this
narrative as a second status list.

| Delivery | Actual outcome | Existing task coverage |
| --- | --- | --- |
| Context during ordinary work | Current wording, conditions, purpose and scoped evidence reach the ordinary host; retained correction cases remain correct; the loaded runtime and actual answer use are observable. Integrate the reviewed candidate without claiming general language understanding. | T708, T714; T707 client boundaries |
| Durable library lifecycle | A reviewed source-linked point survives native save, current recall, correction/supersession, archive, archived recall, restart and recoverable reversal. | T708; T608 lifecycle support |
| Ongoing idea and outcome filing | Normal work produces discoverable ideas, goals, decisions and completed outcomes with actor, scope, conditions, evidence and review state. Wire capture to the actual writer and reader. | T708 |
| Useful library and source controls | Searchable record views, source/Markdown dossiers, current hashes, source links, user/profile/repository boundaries and real Off/Manual/Automatic controls work through the supported backends. | T708, T714 |
| Conditional learning | Existing reviewed-feedback/compiler paths preserve exceptions and overrides, transfer corrections to later ordinary work and expose what was captured, reviewed, fitted and actually used. | T708, T714; T606 valid causal pilot only |
| Settings and recovery | Saved/applied/running state, editor controls, deployment/index/rotation recovery and bounded maintenance work through their real consumers on supported platforms. | T707, T608 |
| Coordination and providers | Existing liaison reservations, adapters, execution, evidence return and recovery support the selected installed provider/model. Manual Codex/Antigravity cooperation can deliver the earlier outcomes now. | T711 |
| Catalogue and navigation | Provenance-aware catalogue, specifically selected licensed activation/pack work and the authorised Source Lens explorer repair remain useful, readable and source-linked. The full station retains its existing dependencies. | T502, T504, T506, T712 |
| Current product and family target | Source/inclusion review, launcher/package/runbook consistency and the preservation-safe Windows/family/selected-USB path agree with the exact product build. Actual target acceptance remains distinct from local preparation. | T715, T707, T709, T710 |

These deliveries cover the existing unfinished work; they are not nine new master
tasks, nine scored stages or a replacement denominator. T707-T710 retain the four
owner outcomes. Conditional selected-use, licence, provider and target gates stay
explicit. T606's broad matrix, historical bulk population and T801-T804 public
release work remain paused/deferred. Ready work can continue while an external
gate awaits the owner or a target device; absence of that evidence is not success.

T708 remains the initial implementation lane. First carry the accepted bounded
v2 correction into the candidate integration, then finish the durable native
filing/recall/archive path and connect ongoing filing and useful library views.
Continue the remaining ready deliveries in dependency order. Reuse working
modules and sealed evidence; do not restart the history audit or turn general
language coverage into an open-ended prerequisite to every coding task. A known
blocking defect still requires repair; uncertain or unsupported meaning must
remain explicit rather than acquiring invented authority.

Antigravity owns the delivery's necessary execution checks and provides commands,
results, source/test/binary identities and actual-path evidence. Codex reviews
the delta and that evidence. Do not run the same passing check again on unchanged
covered inputs simply because another agent is reviewing. Repeat only for a
changed covered input/dependency/environment, changed integration, missing or
contradictory evidence, an actual failure, or a concrete untested runtime boundary;
state the reason. One integrated gate at a meaningful milestone is preferable
to repeated full suites after helper edits. Test counts are not product progress.

Stable runtime-v2 remains selected while candidate work proceeds. Build a fresh
versioned candidate and exact activation preview at an integration milestone;
never mutate the frozen bundle. Existing approval rules still govern installed
bindings, external/user-wide settings, schedules, file migrations, selected
capabilities, USB destinations and publication. Prepare the concrete reviewed
result before requesting any genuinely new approval, and continue independent
in-repository work where safe.

The complete executable handoff and v2 evidence disposition are in
`.codex/recovery/20261023T-conductor-delivery-programme/`. Record actual changed
paths, behaviour, results and remaining acceptance in the existing work log.
Do not stop merely at a green test, a report, one edited helper or the former
six-file boundary; finish the connected usable result or record the precise
external blocker and continue the next ready authorized delivery.
