# Experimental personal context controller

## Reviewed improvement validation 29 October

The current source adds an opt-in improvement review through the existing Lab
HTTP route and typed host. It borrows bounded verification batches, separate
development checks and retained failure outcomes from
[AutoSaddler](https://arxiv.org/abs/2608.23041v1). This is an independent adaptation
around the existing compiler. It does not run an autonomous code-patching or
provider-driven evolutionary search.

`controller_improvement_preview` uses the normal repository, client and
conversation envelope plus `run_id`, reviewed `meaning`, optional evidence
`requirements`, scope/conditions, and a `validation` object. Its `training` and
`development` arrays contain cases with `run_id`, `family_id`, expected `meaning`
and/or expected `requirements`. The two arrays together allow at most 16 cases.
The correction's own episode must appear in training with the same targets.
Development episodes must be distinct from fitted episodes and training text;
family IDs must be disjoint. Family independence is a caller attestation, not a
semantic independence guarantee. Expected targets never enter fitting or runtime
request features. Only the reviewed correction is fitted.

Both model snapshots run through `ModuleRuntime.prepare_context` with the same
frozen configuration and runtime dependencies. This evaluates resolved meaning
and learned evidence proposals, not source retrieval or final-answer usefulness.
The original failure and at least one development case must improve; no case may
regress or remain unscored. Existing failing cases may remain failing and stay
visible. Inactive learning consumers report `not_consumed`; validation never
turns them on. The local validation allowance is 2.5 seconds, separate from model
fitting and ordinary-turn timing.

The inactive preview records fixed, regressed, still-failing, still-passing and
unscored outcomes. Its acknowledgement binds the assessment, candidate model,
configuration, runtime dependencies, source implementation and episode hashes.
The existing exact owner-approved `controller_correction_apply` refuses blocked,
rejected or drifted improvement previews. Plain manual corrections retain their
existing API; a model-consumer pass does not establish held-out ordinary-host
usefulness or owner acceptance.

`controller_correction_reject` records an exact preview rejection with an owner
review and reason. It preserves the original preview, changes no active model
and prevents that preview's later activation. Identical retries are safe while
the host binding remains available. An applied update must first be reversed
through its receipt. `controller_review_history` reads up to 32 recent events
from a bounded 128-event index. Immutable previews, decisions and version/receipt
artifacts remain in the existing profile-scoped auxiliary learning store; this
does not create another memory tier.

The corresponding Lab operations are `lab_improvement_preview`,
`lab_feedback_reject` and `lab_review_history`. They use the existing
`/api/experimental-controller` route and its existing token/scope requirements.
These operations have no dedicated new visual controls. A fresh source runtime
is required to expose the new typed tools; their presence on disk does not prove
the current host loaded them. The experimental store retains its existing POSIX
file-lock requirement and reports unavailable on Windows.

Accepted-outcome counts continue to come directly from the canonical programme
ledger. No progress-word rule automatically requires source and tests. The
previous broad progress-word preview is retired separately without activation.

## Current Learning Lab path, 19 October

The latest direct authorization extends the original configurable engine with real probabilistic circuits, learned wording, joint meaning/evidence dynamics, reviewed versioned learning, automatic eligible episode capture/history proposals, and an actual Lab/host route. Historical commands below remain for earlier experiments. Use these commands for the current source build:

```bash
g++ -std=c++17 -O2 gem-core.cpp -o .codex/recovery/20261021T-source-authoritative-startup/gem-core-native-source
./Workspace-Shield-Pro.sh --app
```

Use **Learning Lab** in the desktop application. It uses the application's own HTTP backend and lazy experimental engine; a separate browser or Lab service is not required. Return to AnisGuard from the Lab header. The main page retains its existing charcoal/green theme; the separate Lab view keeps its permitted styling. Select `personal_discrete`, `personal_hamiltonian` or `personal_damped`; `baseline` preserves the original experiment. Modules can be disabled or observed in shadow. Inspect the frozen configuration acknowledgement and actual per-module counters. The current Lab is explicitly bound to workspace-shield; selecting a different main-page project does not silently move its learning state.

`context_controller_lab.py --repo "$PWD" --native PATH --port 8766` remains an optional isolated diagnostic transport, used in the retained ordinary-host proof. It is not the normal desktop workflow. Do not stop an unrelated listener or start another service merely to open the desktop Lab.

Run a request, inspect its real evidence, correct the independent axes and conditions, and choose direct preference, learned fit, or both. Preview performs offline fitting, showing changes without activation. Applying requires the exact preview acknowledgement; replay reuses the captured situation and learning scope, while new input is labelled separately. Reverse requires the receipt and current version; forgetting refits without the association and prevents rollback resurrection. Original observed episodes remain provenance records. History proposals are pointers for review and never become training labels automatically. Unknown action authority cannot be learned or upgraded by historical evidence.

The controller builds one in-memory index from current repository source each time its native process starts. It does not read or write a prepared-index cache; an older cache file, if present, is left untouched. Learning records remain separately scoped derived state under `.agents/experimental-controller/`; they are not a memory tier. Source bodies are checked again before rendering. Production remains unchanged unless the owner explicitly selects the experimental adapter. See the [current matrix](ANISGUARD_CONTROLLER_IMPLEMENTATION_MATRIX.md) and `.codex/recovery/20261019T-controller-learning-lab/RESULT.md` for exact verification and remaining qualification gaps.

The final exposed comparison ran 2,016 requests across 42 configurations with no execution errors or missed decisive facts; all eight complete profiles delivered 48/48 cases. This is reused authored diagnostic evidence, not natural personal qualification. Feature extraction remains 42/48, and complete configurations over-request evidence more often than baseline. The 19 October actual-repository timings used the former prepared-index/cache-save lifecycle and are historical; they do not qualify the current startup path. On 21 October, startup changed to build one in-memory index from current source, with no prepared-index cache read, write, or save-join. Current measurements and focused verification are recorded in [the source-authoritative startup result](../.codex/recovery/20261021T-source-authoritative-startup/RESULT.md). OS page-cache state is stated with those measurements.

## Configurable persistent engine, 19 October

The owner authorized the complete configurable controller. Version 2 extends the earlier path below with the shared native graph, switchboard, explicit conversation handles, scoped frozen configuration, persistent execution and real selectable method families. See [the implementation matrix](ANISGUARD_CONTROLLER_IMPLEMENTATION_MATRIX.md) for actual mechanisms and qualification gaps. Production remains the default.

From the repository root:

```bash
g++ -std=c++17 -O2 gem-core.cpp -o .codex/recovery/20261019T-configurable-controller/gem-core-configurable
python3 scripts/compare_context_controller.py
```

The comparison runs full presets, module removals, useful interactions and valid orders through actual retrieval/rendering. Use `--help` for bounded cases and actual-repository profiling. Existing 48 cases are exposed authored diagnostics, not a fresh natural holdout. Training uses the development split only. Learned profiles require explicitly prepared models; the comparison prepares clearly labelled fixture models separately from inference.

Launch persistent JSONL calls with:

```bash
python3 context_controller_engine.py --repo "$PWD" --native "$PWD/.codex/recovery/20261019T-configurable-controller/gem-core-configurable"
```

Send one object per line. Open with `{"op":"open","client_id":"my-editor"}` and retain its `context_handle`. Configure with `{"op":"configure","client_id":"my-editor","context_handle":"RETURNED_HANDLE","patch":{"modules":{"graph":{"mode":"active"}}}}`. Run with `{"op":"run","client_id":"my-editor","context_handle":"RETURNED_HANDLE","request":REQUEST_OBJECT}`. The typed request fields are described below. A `turn_override` applies once. Results acknowledge frozen effective configuration and model/index versions. Changes affect subsequent requests.

Saved profiles: `baseline`, `full_hamiltonian`, `full_damped`, `full_discrete`, `fly_tsetlin_successor`, `shadow_hybrid`. Open with `profile` to pin one, or omit it to inherit repository defaults plus conversation overrides. `repository_preview`, exact acknowledged `repository_apply` and receipt-bound `repository_rollback` change experimental controls only. Client IDs/review flags are caller attestations, not authenticated owner identity. Handles expire with the process; saved controls persist.

Share one native index across clients:

```bash
python3 context_controller_engine.py --repo "$PWD" --native "$PWD/.codex/recovery/20261019T-configurable-controller/gem-core-configurable" --serve "$PWD/.agents/experimental-controller/engine.sock"
python3 context_controller_engine.py --repo "$PWD" --connect "$PWD/.agents/experimental-controller/engine.sock" --mcp
```

Run the service and forwarding client in separate terminals. Omitting `--mcp` gives a JSONL forwarder. The private Unix socket refuses collisions and supports bounded concurrent clients; multiple handles remain separate even over one connection. This adapter is not an automatic IDE binding change. `models_preview`, reviewed `models_apply`, version-bound `models_rollback` and `models_export` keep fitting outside inference; save the explicit export for restart. Structural observations never become owner reward automatically.

The source snapshot is immutable: after edits, the engine performs one bounded refresh or refuses further drift. Cached/graph evidence is checked and stale bodies refused. The retrieval-and-capture performance target remains 2,500 ms and a missed target remains visible as `retrieval_target_met=false`. It is separate from the built-in 10,000 ms execution limit shared by queueing, preparation, retrieval and capture. Legitimate multi-branch requests can exceed the speed target without losing their completed evidence or capture. Saved repository controls and explicit conversation/turn deadlines retain their selected limits; the accepted range remains 100–30,000 ms. Cold native startup and source rebuilding have separately bounded lifecycle allowances and are additionally reported in whole-call timing; they are not hidden inside a warm success.

The 30 October native repair removes redundant lifecycle reconstruction and repeated path-policy work within each operation. Source-only collection/rendering skips unrelated memory lifecycle work; memory-bearing operations retain complete supersession and correction resolution. Each native message starts a new path-policy cache, and source identity, content, symlink and scope checks remain at the authoritative boundaries. `candidate_collection_memory_lifecycle_builds` counts collection builds only, while `path_policy_checks` counts policy checks; neither is a claim about useful answers or provider usage. A person selected when a conversation opens remains bound to that handle; changing person requires a new handle.

The counted modules accept `budget.max_operations` from 0 to 2,000,000. One allowance covers all calls/replans within a request; validation/invocation and constant operations are charged before work or cache/outcome mutation. Graph and numerical modules instead expose their own traversal/step/item/cost bounds. Irrelevant controls are refused. An enabled module with no remaining allowance fails visibly; disabling a module skips its mechanism work entirely. All work also shares the remaining request deadline.

Prepared dependencies named `source`, `policy` and `feature_schema` are checked against the actual native index, selected policy and feature contract. `training` and `training_source` identify immutable training provenance, not live runtime state. Unknown dependency keys are refused. A source-bound method needs explicit new preparation after a changed index; an unbound feature model can be reused after refresh while all retrieved evidence is revalidated.

The completed evidence is in [RESULT.md](../.codex/recovery/20261019T-configurable-controller/RESULT.md). The frozen 2,688-request campaign is exposed synthetic engineering evidence; the final guard has a 56-request smoke plus 245 focused Python checks. Baseline decisive delivery is 48/48 cases, compared with 46–47/48 for complete configurations. This does not support changing production defaults. All 17 actual-repository requests measured below 2.5 seconds; cold indexing plus shared all-family preparation and the first request took 8.60 seconds. This is a cold-start miss, not a hidden warm success. Natural intent/usefulness and actual host adoption remain unqualified.

Repeat the actual-repository profile (fresh output directory required):

```bash
python3 scripts/compare_context_controller.py --actual-repo "$PWD" --output .codex/recovery/controller-actual-repeat --repeats 3
```

To exercise a complete preset interactively with the retained **authored diagnostic** models, add `--models "$PWD/.codex/recovery/20261019T-configurable-controller/DIAGNOSTIC_MODELS.json"` to the engine command, then open with `"profile":"full_hamiltonian"`. These models belong to this exact repository; no genuine personal learning is implied. Use `models_preview`/reviewed activation for your own examples and export explicitly for restart. The comparison command prepares its own labelled models and never requires them in production.

Disable by stopping selection and the owned experimental process. Preserve receipts, versions and preimages; final recovery evidence binds reversal to posthashes. Frontend controls, Windows, release inclusion and current IDE adoption remain separately unverified.

## Earlier first-path interface and evidence

This is a runnable, explicitly selected Linux experiment. It preserves the original request, larger project purpose, conditional preferences, corrections and unresolved evidence while connecting interpretation, policy, actual native retrieval, selection and safe packet rendering. It is a foundation for an adaptive personal context controller, not a finished semantic model or automatic host conductor.

The owner's current implementation authorization supersedes the earlier design-only hold for this experiment. Production defaults must remain unchanged. An explanation-only request does not authorize changing those defaults; a saved setting or implementation file does not establish that the current chat adopted it.

## What runs

`context_controller.py` validates the typed request and source scope, extracts real bounded features, produces grounded alternatives, selects several evidence requirements through rules or a frozen learned tree, probes the native scoped index, selects dependency-aware candidates, calls the existing safe renderer and assesses the actual emitted lines. The packet includes the owner context and a compact post-render status describing missing evidence and conditions.

Optional contrast checking uses reviewed conditional episodes. An observed task record can reopen an inferred phase and affected plan without dropping unrelated valid candidates. A current explicit instruction retains priority. Unknown conditions do not apply a correction or count as successful evidence. Tests and implementation evidence have distinct roles. Source identity failures are never bypassed by a baseline fallback.

The observation/review flags are caller attestations. They are not authenticated owner identity or independent proof of a claim. Runtime adoption requires an eligible referenced runtime observation; finding acknowledgement code is insufficient.

The native experimental command builds a source-identity-bound in-memory index. It does not read/write the production index or learn HeLa associations. Root directory identity is checked during operations. Actual capture/build reads are bounded, and selected bodies are revalidated. Existing whole-record, correction-group, identifier, negation and complete-line rendering rules remain in use. Opt-in selection retains proposal order, shares the total line allowance and can retain several source windows and companion files; ordinary native callers retain their existing behaviour. Sharing prevents a first excerpt from starving every companion, but can still leave a long decisive span outside the smaller window. Post-render assessment must expose that limit.

## Run it

From the repository root, build an experimental executable without replacing the installed `gem-core`:

```bash
mkdir -p .codex/recovery/20261019T-context-controller-implementation
g++ -std=c++17 -O2 gem-core.cpp -o .codex/recovery/20261019T-context-controller-implementation/gem-core-experimental
```

Run the synthetic matrix and retained-source diagnostic substitutions:

```bash
python3 scripts/run_context_controller_replay.py --order-comparison --retained --output .codex/recovery/20261019T-context-controller-implementation/replay-final
```

The runner's default output directory is `.codex/recovery/20261019T-context-controller-implementation/replay`; the command above selects the final retained run after the delivery repair. It records source/fixture/binary identities, complete stage traces, emitted packets, source-body-only decisive-fact scores, feature extraction errors, condition failures and latency. A changed output path can be supplied with `--output`. The corpus materialiser refuses source drift. Save an earlier result before deliberately rerunning changed implementation; exposed fixtures do not become a new blind test.

The retained diagnostic preflight uses actual native retrieval/rendering for D02, D03, D06, D13, D18 and D23. Correct requirements, candidates or preserved packets are explicitly diagnostic substitutions. No host answer is fabricated. D18 has no owner-acceptance evidence in that source corpus.

This run also retains an authored realistic request against the current repository:

```bash
python3 context_controller.py --mode isolated --request .codex/recovery/20261019T-context-controller-implementation/demo-request.json --config .codex/recovery/20261019T-context-controller-implementation/demo-config.json --native .codex/recovery/20261019T-context-controller-implementation/gem-core-experimental
```

That request asks about stopping early, saved settings and current chat adoption under an explanation-only exception. Its supplied context references actual repository documents and the superseded design hold. The request is a demonstration, not a separately owner-labelled evaluation case. Missing live-consumer evidence remains missing.

For a custom request, use schema version 1 with `request_id`, canonical absolute `repo_scope`, verbatim `text`, `project_purpose`, `constraints` and bounded `observations`. Each observation requires `id`, `kind`, `text`, exact `repo_scope`, `reviewed` and positive integer `revision`; optional fields include `conditions`, `supersedes`, `status` and `evidence_refs`. References are scoped paths or objects with `path` and optional `line_start`/`line_end`. Original wording stays in the result snapshot. Evaluation labels such as `gold`, `expected` and `evaluation` are rejected from request inputs.

A configuration JSON selects:

```json
{
  "schema_version": 1,
  "mode": "isolated",
  "policy": "rules",
  "order": "interpret_first",
  "contrast": false,
  "max_bytes": 8192,
  "max_candidates": 12,
  "max_revisions": 2,
  "timeout_s": 10
}
```

Pass it with `--config PATH`. Set `policy` to `learned` and pass an explicit frozen JSON tree or store snapshot using `--policy PATH`. Set `order` to `recall_first` for a real initial native probe before interpretation. The extra work is timed. `contrast: false` disables contrast; `max_revisions: 0` disables evidence-driven phase revision. Mandatory identity/correction/delivery safeguards remain enforced.

`--mode shadow` runs the explicit-rule baseline and the selected experimental policy. Its top-level packet remains the baseline packet; the candidate result is under `shadow`. Both are local experimental results. It does not send either to a host or silently replace production retrieval. The total shadow deadline covers both paths.

## Replaceable boundaries and state

| Boundary | Implemented port and ownership |
| --- | --- |
| Typed request and guards | `context_controller_contract.py`: schema, scope, label isolation, reference/span and candidate validation; immutable owner snapshot |
| Meaning and applicability | `extract_features`, `observation_states`, `interpret`: bounded literal/structured grounding, alternatives and three-valued conditions; inferred request-local state |
| Conditional evidence policy | `predict_requirements`: explicit rules or learned multi-output categorical CART; frozen policy parameters |
| Contrast | `contrast_check`: grounded supporting/contrasting records and unresolved discriminators; no implicit training |
| Actual evidence | `NativeEvidence.retrieve` and opt-in native JSONL `retrieve`: scoped candidates with versioned source identities and competing spans |
| Selection | Requirement-aware coverage and correction precedence, with blocked dependencies and disclosed omissions; request-local proposals |
| Safe delivery | `NativeEvidence.render` → existing native composer/renderer, plus reserved context/status envelopes; actual emitted line telemetry |
| Learning | Reviewed store init/preview/apply/rollback; derived versioned policy state, separate from inference and repository memory tiers |

The earlier first path supported interpretation-first and recall-first. Version2 above now adds actual feature codes, temporal priors and guarded plans. Independent parallel joins and general joint semantic inference remain extension points. A declared composite can replace several ports while retaining scope, provenance, correction and delivered-coverage guarantees. The architecture and revisit conditions are in [the revised design](research/ANISGUARD_HYBRID_CONTEXT_REVIEW_2026-10-19.md); subsequent direct implementation authorization supersedes its historical design-only status.

## Reviewed correction and rollback

The policy store is an explicitly selected directory inside the requested repository. It retains all versions and examples, including superseded lineage and rare exceptions. The current version is `current.json`. Inference only reads it.

Create a store from a JSON list of reviewed training examples:

```bash
python3 context_controller_policy.py init --repo "$PWD" --store "$PWD/.codex/recovery/context-policy" --examples TRAINING_EXAMPLES.json
python3 context_controller_policy.py inspect --repo "$PWD" --store "$PWD/.codex/recovery/context-policy"
```

An example has `id`, `family`, `features`, `requirements`, `reviewed: true` and `provenance`. A correction example can supply `supersedes` links. The fitter retains the historical records but excludes superseded examples from training. Actual owner-reviewed examples and synthetic fixture examples must have different provenance.

Preview an update; it does not change the selected policy:

```bash
python3 context_controller_policy.py preview --repo "$PWD" --store "$PWD/.codex/recovery/context-policy" --examples CORRECTION_EXAMPLES.json --reason 'Reviewed conditional correction'
```

Review the receipt and new version. Apply with its `receipt_id` and exact `ack_sha256`, a named reviewer and `--reviewer-kind owner`, `fixture` or `delegate`:

```bash
python3 context_controller_policy.py apply --repo "$PWD" --store "$PWD/.codex/recovery/context-policy" --receipt RECEIPT_ID --ack-sha256 PREVIEW_ACK --reviewer REVIEWER --reviewer-kind fixture
```

For rollback, use the same receipt ID and acknowledge its **post_sha256**:

```bash
python3 context_controller_policy.py rollback --repo "$PWD" --store "$PWD/.codex/recovery/context-policy" --receipt RECEIPT_ID --ack-sha256 POST_SHA256 --reviewer REVIEWER --reviewer-kind fixture
```

Apply and rollback use a lock, pending receipt, immutable version preimages, atomic replacement, post-hash verification and drift refusal. Interrupted finalisation can resume with the same receipt. Newer changes must be reversed in order; an old receipt cannot overwrite them. The fixture lifecycle demonstration is retained in the implementation recovery directory and explicitly uses `reviewer_kind: fixture`. No real human review is inferred from that demonstration.

To disable the experiment, stop invoking its CLI/adapter and continue using the unchanged installed MCP/native path. No settings, binding or memory rollback is necessary because those were not changed. Keep all policy receipts and version files. A source rollback patch and exact pre/post hashes are retained in the implementation recovery directory; check its preconditions before reversing code, preserving intervening user edits. Do not reset the worktree or delete recovery data.

## Verification and limits

Focused verification:

```bash
ANISGUARD_EXPERIMENTAL_CORE="$PWD/.codex/recovery/20261019T-context-controller-implementation/gem-core-experimental" ANISGUARD_NATIVE_BOUNDS_PROBE="$PWD/.codex/recovery/20261019T-context-controller-implementation/native-bounds-probe" python3 -m pytest -q tests/test_context_controller.py tests/test_context_controller_policy.py tests/test_context_controller_native.py tests/test_context_controller_replay.py
```

The native core gate and ordinary-packet differential are recorded separately. The installed executable is unchanged. Results and exact hashes belong in `.codex/recovery/20261019T-context-controller-implementation/RESULT.md` and its receipts, rather than treating this guide as a fixed benchmark report.

The 48 authored cases form 12 synthetic scenario families with a six-family development/six-family holdout split. They are template-related engineering fixtures. Manual feature and fact labels are outside controller inputs; they are not independent owner-review or natural generalisation evidence. Corrections can be supplied normally as context; hidden test labels cannot. Repeated runs after integration repairs are regression evidence, not fresh blind tests.

Current extraction recognises bounded literal cues, explicit phases, reviewed records and simple conditions. It does not understand arbitrary novel wording. Structural obligation coverage is distinct from decisive-fact sufficiency, which the evaluator checks in actual numbered source bodies. It is also distinct from useful host action, which this local runner does not measure. No automatic personal-memory promotion or continual online learning is implemented.

| Feature contract field | Observed state |
| --- | --- |
| Default and scope | Verified opt-in CLI/adapter; production unchanged; exact repository scope |
| Linux execution | Verified native retrieval/rendering, Python orchestration and POSIX policy lifecycle |
| Frontend, HTTP and native MCP selection | Unavailable for this experiment; no control, route or advertised MCP tool added |
| Windows and packaging | Unverified/unavailable integration; POSIX policy locking and pipe transport have no Windows acceptance |
| Deploy/remove/settings/global files | Not used; no production deployment or account action |
| Real client loading and usefulness | Unverified; emitted local packets do not prove host invocation, adoption, interpretation or useful action |
| Billing and production latency | Unmeasured; local bytes/timings are not provider token savings or stable tail guarantees |

The next development decision must distinguish the candidate-pool limit from feature-grounding and actual owner usefulness. Preserve the broader goal: understand intent and conditional exceptions, keep the project purpose visible, obtain decisive evidence and support useful permitted action. Do not adopt the learned policy solely because its fixture requirement labels improve.
