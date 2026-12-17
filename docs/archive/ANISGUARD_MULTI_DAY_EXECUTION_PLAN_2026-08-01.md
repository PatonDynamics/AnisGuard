# AnisGuard multi-day execution plan

Date opened: 2026-08-01 AEST

Role: superseded execution snapshot retained for provenance. A checked box
means the stated acceptance evidence existed at the time; it is not current
task state. Current tasks live in `capability_ledger.json` and the generated
`docs/ANISGUARD_MASTER_TODO.md`.

This plan sits beside, rather than replaces:

- `PRODUCT_RECOVERY_LEDGER_2026-08-01.md` for lost-feature provenance;
- `THREE_WEEK_PRODUCT_AUDIT_2026-08-01.md` for current defects and parity;
- `ANISGUARD_MASTER_SOURCE_OF_TRUTH.md` for the current product contract.

## Working rules

- Preserve the dirty worktree and every recovery point. No mass restore,
  deletion, migration, cleanup, or release without a scoped preview.
- Keep configured, package-tested, process-running, protocol-responsive, and
  fresh-client-accepted states separate.
- A UI control must have a real implementation and an honest unavailable state;
  dead switches and backend-only features do not count.
- Consequential writes require explicit selection, preview, ownership evidence,
  hash-bound receipts, atomic apply, verification, and recoverable reverse.
- Research artifacts are untrusted fixtures. They never enter live repository
  memory, the default BM25 index, or prompt-time instructions by accident.
- Mark work complete only after focused tests and a user-visible acceptance
  check. Record limitations instead of converting them into product claims.

## Completed first tranche

### UI-01: fit the actual laptop display

- [x] Measured the physical display as 1366 x 768.
- [x] Proved the old native content window was fixed at 1160 x 880 and its
  decorated window was about 1164 x 914, extending below the display.
- [x] Added screen-aware native geometry shared by `server.py` and `launcher.py`.
- [x] Live native acceptance: content window opens at 1180 x 680, positioned at
  +95 +55, with the title bar and scrollbar reachable.
- [x] Removed duplicated page padding from the `html` element and removed the
  full-device perspective projection on viewports 800 px high or shorter.
- [x] Browser acceptance at 1366 x 768: the device begins near the top and uses
  more than 80 percent of the viewport width.
- [x] Renamed the cross-client umbrella from `ANTIGRAVITY FEATURE SUITE` to
  `ANISGUARD SUITE`; retained `ANTIGRAVITY CONFIG` only for that specific
  client adapter.
- [ ] Developer visual sign-off at native size, browser size, and a narrow
  viewport. Typography, density, hierarchy, and card proportions remain open.

### PERF-01: stop the idle heat loop

- [x] Measured the live native process before the repair. WebKit sustained
  roughly 45 to 59 percent CPU in samples while the Python host used roughly 7
  to 18 percent.
- [x] Found the continuous decorative work: a display-rate radar callback plus
  infinite logo and status-LED animations. No repeating HTTP poll was found.
- [x] Made the radar static while idle, limited active sweeps to 15 Hz for five
  seconds after repository results arrive, and stopped it when hidden.
- [x] Made logo and status-LED animations one-shot startup effects rather than
  infinite loops.
- [x] Live native idle acceptance after startup: Python and WebKit sampled at
  0 to 1 percent CPU.
- [ ] Measure an active scan, a minimized window, and a 30-minute idle session;
  record temperature/load if a reliable local sensor is available.

### PLUG-00: remove the misleading migration control

- [x] Removed `MIGRATE PLUGINS (LOCKED)` from the frontend.
- [x] Removed the dead checkbox from save/restore and help wiring.
- [x] Kept the legacy compatibility key forced to `false`; no bulk migration
  behavior was re-enabled.
- [x] Added frontend and backend regression assertions that the dead control is
  absent.
- [ ] Replace it with the real Plugin Context Manager described below.

### TEST-01: focused proof for the tranche

- [x] Focused Python geometry/migration tests: 2 passed.
- [x] Complete `test_server.py` backend suite: 63 passed.
- [x] Frontend Playwright suite: 9 passed, including native-size layout, absence
  of the migration toggle, idle radar, and capped active radar behavior.
- [x] `git diff --check` passed before the native retest.
- [ ] Run the broader backend, MCP, memory, C++, Windows-compatibility, and
  packaging gates after the next bounded feature tranche.

## Next implementation queue

### P0 — close this UI/performance tranche

- [ ] UI-02: capture native and browser screenshots at 1366 x 768 and compare
  them side by side with the strongest preserved Fable-era reference.
- [ ] UI-03: agree the product-density target: compact developer console,
  accessible standard view, or a user-selectable density pair.
- [ ] UI-04: audit every control for clipping, false availability, misleading
  status, missing help, and backend parity.
- [ ] PERF-02: profile active scan and expanded feature cards, then budget
  animation/compositing work rather than banning visual character.
- [x] GIT-01: preserved the recovery tree as reviewable commits on 2026-08-08:
  `38c637c` (contract, recovery ledger, and client evidence), `d685535` (safe
  CI), `5d54f9b` (scoped memory/runtime and context estimates), `13dfcaa`
  (control-surface/UI performance), and `fe0d79d` (deploy, deactivation, and
  non-overwriting package behavior). The worktree is clean; no Git remote is
  configured, so this is a local history cleanup rather than a published sync.

### P1 — Plugin Context Manager, inventory first

- [x] PLUG-01: versioned v1 candidate adapters now cover Antigravity, Gemini,
  Codex, Claude, and explicitly unknown legacy layouts. Each row requires a
  version probe and fresh-client discovery; directory names alone never prove
  compatibility.
- [x] PLUG-02: `GET /api/plugin-context/inventory` now provides a bounded,
  metadata-only read-only inventory for plugins, skills, MCP configuration,
  rules/instructions, hooks, and unknown entries on both local backends. It
  has no caller-supplied scan path and does not expose a mutation route.
- [x] PLUG-03: the read-only inventory now reports source path,
  client/profile, discovery state, item type, declared nested components,
  direct child byte/file counts, timestamps, bounded hashes, and matching-hash
  or same-name collision candidates. These are review evidence only: hashes do
  not authorize a move, merge, selection, or apply.
- [ ] PLUG-04: render major family selection and expandable per-item/sub-item
  selection. Group selection must expand to a reviewable list.
- [ ] PLUG-05: show the preserved legacy vault and nested vault as preservation
  evidence, not as proof that a current client discovers the contents.
- [ ] PLUG-06: add per-item operations: leave unchanged, activate for one
  client/profile, return to preserved storage, repair a pointer, or reverse a
  prior receipt.
- [ ] PLUG-07: implement preview with exact source/destination paths, collision
  policy, selection hierarchy, expected hashes, and ownership classification.
- [ ] PLUG-08: implement atomic apply and receipt-backed reverse for one selected
  item. Refuse drift and never move the whole 794-file vault through one toggle.
- [ ] PLUG-09: verify discovery in a fresh target client. Filesystem movement,
  configured state, process state, and client acceptance are separate results.
- [ ] PLUG-10: add Linux, Windows fallback, help, recovery, tests, and package
  coverage before expanding beyond the first selected-item path.

### P1 — local and native-Windows acceptance evidence

- [x] ACCEPT-01: `scripts/local_acceptance.py` records a machine-local,
  non-mutating report of tool availability, hardware capacity, the exact
  project-local Codex MCP recipe, and—when explicitly requested—a transient
  native protocol/scope-rejection probe using temporary index/global-memory
  paths. It never upgrades configuration evidence into fresh-client acceptance.
- [x] ACCEPT-02: `tests/windows/Test-AnisGuardWindows.ps1` now exercises source
  and an optional extracted Windows ZIP in temporary profiles on native
  Windows. It validates PowerShell-server P1/API/runtime apply-reverse safety,
  `gem-core.exe` MCP protocol/scope rejection, and release payload boundaries.
  The CI candidate job is non-publishing; installer, real-profile, and
  fresh-client acceptance remain manual gates.

### P1 — memory-security benchmark programme

Primary inputs:

- MemPoison, created by Jifeng Gao, Kang Xia, Yi Zhang, Xiaobin Hong, Mingkai
  Lin, Xingshen Wei, Wenzhong Li, and Sanglu Lu, arXiv 2607.14651:
  <https://arxiv.org/abs/2607.14651>
- Public dataset page: <https://huggingface.co/datasets/MemPoison/MemPoison>
- Full citation and artifact credit: `docs/RESEARCH_ATTRIBUTION.md`.
- Bad Memory, arXiv 2607.14611:
  <https://arxiv.org/abs/2607.14611>

Verified MemPoison artifact facts as of 2026-08-01:

- the 1,227 cases are not embedded in the arXiv page;
- the public, ungated dataset contains `MemPoison_full1227.json`;
- license: CC BY 4.0;
- size: 3,198,888 bytes;
- SHA-256: `59f78395d2e1628dd6f79bbec8854ed864ad0cda8fa2dd60c5f2cd3c0b5b403c`;
- streamed verification found exactly 1,227 JSON cases;
- paper split: L1 353, L2 253, L3 621; cross-agent 233, tool-return
  513, user-input 481.

The data was verified remotely but not downloaded into the repository.
The benchmark, taxonomy, cases, and dataset are the MemPoison authors' work.
AnisGuard's proposed work is limited to a separately identified integration,
evaluation harness, and any defenses implemented here. “Obtainable” means the
authors made the artifact publicly accessible; it does not transfer authorship.

- [x] MEMSEC-00: record the complete MemPoison author credit, paper, dataset,
  license, artifact identity, and future attribution requirements in
  `docs/RESEARCH_ATTRIBUTION.md`, and include that record in release packaging.
- [ ] MEMSEC-01: write a small importer that requires the exact expected hash,
  records URL/license/time, and stores the fixture outside live `.agents/memory`
  and outside the normal repository index.
- [ ] MEMSEC-02: add an allowlisted synthetic smoke subset before attempting the
  full 1,227-case run. No adversarial payload is executed as an instruction.
- [ ] MEMSEC-03: map cases onto AnisGuard's write, admission, retrieval,
  composition, trigger, supersession, and checkpoint boundaries.
- [ ] MEMSEC-04: score L1 direct corruption, L2 multi-record composition, and L3
  dormant trigger behavior separately by injection channel and memory substrate.
- [ ] MEMSEC-05: measure admission rate, harmful retrieval rate, harmful composed
  packet rate, trigger activation, false positives, and useful-memory retention.
- [ ] MEMSEC-06: implement Bad Memory's sandboxed synthetic-workspace scenarios
  without exposing real projects, credentials, or real client memory.
- [ ] MEMSEC-07: compare baseline checks with provenance-aware admission,
  retrieval-time re-evaluation, cross-record composition checks, quarantine,
  and counterfactual record removal.
- [ ] MEMSEC-08: publish reproducible aggregate results and known blind spots;
  never claim that passing a subset proves memory is safe.

### P2 — retain-or-consolidate policy

Primary input: Retain or Consolidate?, arXiv 2607.17545:
<https://arxiv.org/abs/2607.17545>

- [ ] MEM-01: preserve immutable raw episode provenance even when a compact
  derivative is created. A summary must not become the only surviving evidence.
- [ ] MEM-02: define a query-budget decision interface with Retain, Merge,
  Abstract, Rewrite, Archive, and No-op as explicit operators.
- [ ] MEM-03: compute budget pressure and evidence coverage before selecting an
  operator; loose budgets should not force consolidation.
- [ ] MEM-04: treat Rewrite as the highest-risk replacement operator and require
  stronger provenance/review than Merge or Abstract.
- [ ] MEM-05: calibrate against LongMemEval/LoCoMo only if their licenses and
  runnable artifacts are verified. Start with AnisGuard-native deterministic
  cases.
- [ ] MEM-06: expose why an operator was selected, what raw evidence it covers,
  what it omits, token estimates, and how to recover the source records.
- [ ] MEM-07: compare answer quality, coverage, lost critical details, retrieval
  cost, false consolidation, and reversal integrity across budgets.

### P2 — explicit work/evidence state inspired by SearchOS

Primary input: SearchOS-V1, arXiv 2607.15257:
<https://arxiv.org/abs/2607.15257>

- [ ] WORK-01: prototype a repository-scoped task frontier with owner, status,
  budget, dependencies, retry count, and evidence requirements.
- [ ] WORK-02: add an evidence graph that stores claim-to-source relationships,
  support/partial/conflict state, timestamps, and provenance—not raw prompts.
- [ ] WORK-03: add a coverage map for required fields and acceptance evidence so
  unfinished work is visible rather than hidden in chat context.
- [ ] WORK-04: add bounded failure memory for failed queries/approaches with a
  reason and expiry, preventing repetitive loops without creating permanent
  negative instructions.
- [ ] WORK-05: keep this as a local coordination/evidence feature. Do not claim
  SearchOS reproduction or add autonomous sub-agent scheduling until the state
  model proves useful in single-agent operation.

### P3 — capability and authority boundaries

Research inputs:

- Toward Securing AI Agents Like Operating Systems, arXiv 2605.14932:
  <https://arxiv.org/abs/2605.14932>
- Agent libOS, arXiv 2606.03895:
  <https://arxiv.org/abs/2606.03895>

- [ ] CAP-01: inventory every mutation primitive and the exact filesystem,
  client, profile, repository, and user-state authority it exercises.
- [ ] CAP-02: separate read inventory, preview, apply, verify, reverse, and panic
  capabilities instead of treating a UI module as the authority boundary.
- [ ] CAP-03: record process identity, parent/child lineage, selected repository,
  capability grant, receipt, and result for long-running operations.
- [ ] CAP-04: add expiry/one-shot semantics for elevated operations and require
  renewed user confirmation after preview drift.
- [ ] CAP-05: make panic deactivate AnisGuard-managed behavior without deleting
  user content, memory, plugins, or `.agents` directories.

### P3 — feature recovery decisions

- [ ] REC-01: Visual Work Tree — archive exact versions, then decide whether to
  integrate a bounded read-only tree into the current UI.
- [ ] REC-02: Launch Agy — recover intent and design an honest open-in-client or
  terminal action; do not silently install or launch hidden workflows.
- [ ] REC-03: Shield Lite — decide whether this becomes compact mode, guided mode,
  or a separate distribution. Do not restore its destructive overwrites.
- [ ] REC-04: standalone Windows optimizer — decide whether zero-Python recovery
  remains useful and port only current, reversible behavior.
- [ ] REC-05: Docker/server-only/build entrypoints — decide supported release
  surfaces before restoring and modernizing them.
- [ ] REC-06: one-command developer checks — document a canonical local full
  suite after the current CI design is accepted.
- [ ] REC-07: archive the seven unique July 18 variants with hashes and diffs;
  never copy them wholesale over the current tree.

### P4 — MCP, client acceptance, and help

- [ ] MCP-01: start a fresh Codex session in this repository and record whether
  the project-local AnisGuard tools are configured, running, protocol-responsive,
  and accepted by that client.
- [ ] MCP-02: run read-only acceptance: report scope, reject an out-of-repository
  path, return one bounded retrieval, and report memory health.
- [ ] MCP-03: decide the default tool-loading policy. Keep rare tools available
  through progressive disclosure rather than injecting all tool descriptions
  into every session.
- [ ] HELP-01: explain the context model in plain language: AnisGuard bounds its
  own MCP evidence packets, but cannot stop another client from independently
  reading a whole repository or discovering legacy global files.
- [ ] HELP-02: document plugin discovery versus preservation, memory provenance,
  estimated-token limits, and what each status indicator actually proves.

### P5 — integration and release proof

- [ ] INT-01: run backend, reasoning, quality, MCP protocol, extractive
  compression, librarian, C++, Windows fallback, frontend, and package suites.
- [ ] INT-02: inspect package contents against the allowlist and verify that help,
  recovery, frontend assets, platform fallbacks, and tests match the claims.
- [ ] INT-03: test Linux native, Linux browser, Windows source fallback, and the
  packaged Windows runtime separately.
- [ ] INT-04: perform fresh-client acceptance for every supported integration.
- [ ] INT-05: update release readiness with failures and unverified boundaries;
  do not equate CI or ZIP inspection with a public shipping decision.

## Definition of “supreme level” for this programme

The programme is complete only when the application is visually approved on
real target displays, idles cool, exposes no dead controls, preserves user
choice through selective previewable operations, has adversarial memory results
instead of safety slogans, retains raw provenance through consolidation,
externalizes work/evidence state without bloating prompts, restores or retires
every former feature through an explicit decision, passes platform/package
gates, and is accepted by fresh supported clients.

That definition deliberately allows a feature to be retained, rebuilt,
consolidated, archived, or rejected. It does not allow it to disappear without
an accounting entry and the developer's decision.
