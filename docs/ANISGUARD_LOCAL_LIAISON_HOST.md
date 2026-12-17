# Local Codex liaison host

Liaison uses the repository-scoped board to hold task authority and review.
The Linux station schedules the approved work, and separate provider adapters
start and observe the corresponding client turns. The capability ledger records
current task and acceptance state (N07, T711 and T716).

## Linux station and user service

The station can wait for a scheduled time or an approved event in a process
independent from the viewer. Start it directly with
`python3 scripts/liaison_station.py serve --repo /absolute/project --codex-path /absolute/codex`.
The station viewer can review and authorize prepared work, pause later work,
cancel the original dispatch and inspect the resulting review record.

The optional user-systemd service starts the same worker at user-manager
startup and supervises it after failure. Use
`python3 liaison_station_service.py preview-install --repo /absolute/project --codex-path /absolute/codex`
to inspect the exact binding. The `install` command takes the same arguments
and `--acknowledge-preview` with that preview ID. Use `preview-disable` and
`disable` with the returned acknowledgement to stop and detach a managed unit.
`inspect` reports the current manager and unit state.

The service verifies the worker and executable identities and acquires the
station lease before reporting ready. The user manager controls login and
logout behavior. Where systemd linger is disabled, readiness before login
requires an independently configured user manager.

The transient Linux service was observed to restart and clean up after
termination. The persistent install and detach paths were exercised with
disposable fixtures. Super Pleb dispatch, a persistent owner service and paired
workstation operation remain open.

## Parallel Codex and Antigravity work

One station can run one approved Codex objective and one approved Antigravity
objective at the same time in a selected repository. One objective can also
list approved steps for different providers. Each step runs under its own
prepared request and the next step starts after acceptance of the current one. The viewer shows
the requested provider and model, pending approvals, the host state and the
reviewable result. A provider's unresolved reservation holds its slot while the
other provider can continue. Restart checks the retained reservation.

The Linux Station can forward a one-time Codex approval on the original live
connection. Review the exact command or bounded text diff before choosing
**Approve once** or **Decline**. File updates require an existing claimed file
and an exact patch. The Station keeps the preimage before forwarding and checks
the applied bytes before accepting the result for review. File creation,
deletion, moves and wider permission grants are outside this approval route.

The Station now displays a hash-bound validation report for the proposed full
file bytes, including individual `pass`, `fail` and `unknown` results. A known
failure prevents forwarding acceptance. An unsupported parser or incomplete
analysis remains `unknown` for an explicit owner decision. The report is checked
again when recording that decision and immediately before forwarding it; changed
source or report evidence requires a fresh approval. These checks cover this
managed file-approval route, not arbitrary editor writes or other host tools.

Source recovery is separate from `liaison.reverse`, which restores board JSON.
For a completed or reconciled host turn, inspect its exact source receipt under
`.agents/working/liaison-host-file-recovery-v1/` and run:

```sh
python3 scripts/liaison_host.py file-reverse-preview --repo /absolute/project --file-receipt REQUEST_ID-APPROVAL_SHA256
python3 scripts/liaison_host.py file-reverse --repo /absolute/project --file-receipt REQUEST_ID-APPROVAL_SHA256 --acknowledge-preview PREVIEW_SHA256
```

The new schema-2 receipt preserves original bytes, ownership, mode and candidate
validation hash. Restoration refuses later content changes, changed modes,
symlinks, hardlinks and active source-writing coordinators. It retains displaced
bytes in a separate reversal receipt before replacing any source. Each file is
atomic; a partial multi-file failure keeps its receipt and requires a fresh
preview. Repeating a completed restoration is harmless while the restored bytes
remain current. Legacy receipts remain preserved for inspection and do not gain
missing ownership or mode evidence retroactively. Restoring source does not
restore board state, memory or provider activity, and makes any result bound to
the displaced source stale.

**Renew lease** extends the existing objective and claim generations within
their board session limit. If a board update only partially applies, the
Station retains a receipt with the exact affected claims. An objective with
`review_between_steps` waits for an explicit decision on each saved result
before releasing its next prepared step. A needs-work decision stops the
sequence. The board's own dependency and result acceptance rules still apply.

After the claim expires or the board session closes, the Station can still
show the exact saved answer. Reporting it to the board requires a current task
binding.

Antigravity `prepare` uses the same repository board with a live Antigravity
claim and accepts `START LOCAL ANTIGRAVITY CLI` as its start attestation. It
checks the pinned installed CLI, exact task and source hashes. On Linux x64 the
worker uses bubblewrap and `xdg-dbus-proxy`. It passes approved text over stdin,
uses an isolated workspace and profile, and denies tool execution. The cached
sign-in goes through a proxy restricted to the client's Secret Service methods.
The worker connects to the provider. Local interruption is visible, and remote
cancellation requires provider evidence.

Run `python3 liaison_antigravity.py --help` for the exact preparation, dispatch,
inspection and review commands. Prepare independent objectives for concurrent
work, or one reviewed sequence for serial work. Preview each objective in the
station and authorize that exact preview. Both providers have completed
overlapping signed-in tasks in an isolated workspace with the viewer closed.
The review route returned both exact results for the caller to inspect. The
Codex fixture supplied its evidence in the task brief, while Antigravity read
the approved text sent over stdin. Live signed-in run (archived local recovery record: `.codex/recovery/20261111T-owner-build-audit/liaison-parallel-live-1794362943072458494/RESULT.json`)

## Single-turn host scope

`liaison_host.py` and `scripts/liaison_host.py` provide an explicit local Python
CLI. There is no background listener, automatic wake-up, HTTP execution route,
provider proxy or global installation. Initial execution requires a POSIX host
and an owner-selected installed Codex executable. Windows and paired remote
workstations need separate qualification.

The `environment` command first inspects the selected local executable and
effective MCP identifiers without creating a thread or calling a model. The
caller starts and claims a normal scoped board task, obtains its immutable
binding, builds a bounded envelope including the executable hash and disabled
server snapshot, previews it, and acknowledges that exact preview to start one
read-only Codex turn. `binding`, `preview` and `inspect` are
read-only repository operations; `environment` starts only a local configuration
probe. `start`, `reconcile` and `cancel` can update the auxiliary execution
journal. Labels identifying the task origin and the preferred lead are separate:
Codex may lead a task initiated by Antigravity. Labels are attestations, never
authentication or permission grants.

The executable, task identity, claim generation, brief/acceptance hashes,
declared read paths, chosen model/effort and output/time bounds belong to the
acknowledged envelope. Never reuse another project's envelope or configuration.
Run `python3 scripts/liaison_host.py --help` for the exact local arguments.

## Reusable task adapter

`liaison_adapter.py` and `scripts/liaison_adapter.py` replace the need to copy a
qualification's hard-coded task, repository or executable. The existing liaison
session and task must already exist, with a cooperative Codex claim. The adapter
derives the task-origin actor, current brief/acceptance/claim hashes and installed
executable/MCP snapshot. Labels remain caller attestations.

The bounded request contains `request_id`, `repo_scope`, `session_id`, `task_id`,
`lead`, `allowed_paths`, `owner_start_ack` (exactly `START LOCAL CODEX HOST`),
`model`, `effort`, `timeout_seconds` and `output_max_bytes`. Paths and JSON input
must belong to the selected repository. Preparation prints a frozen envelope and
host preview; it starts no model turn and writes no board or journal state.
Save that JSON as a new prepared file inside the repository before starting.

```sh
python3 scripts/liaison_adapter.py prepare --repo /absolute/project --request request.json
python3 scripts/liaison_adapter.py start --repo /absolute/project --prepared prepared.json --acknowledge-preview host-EXACT_PREVIEW_ID
python3 scripts/liaison_adapter.py inspect --repo /absolute/project --request-id REQUEST_ID
python3 scripts/liaison_adapter.py reconcile --repo /absolute/project --request-id REQUEST_ID
python3 scripts/liaison_adapter.py cancel --repo /absolute/project --request-id REQUEST_ID
python3 scripts/liaison_adapter.py review --repo /absolute/project --request-id REQUEST_ID
```

`--codex-path` selects an installed executable during preparation; otherwise PATH
discovery is used. Start and recovery retain that exact executable binding.
Changes to the prepared packet, task, source, claim, executable or effective MCP
snapshot refuse dispatch. Once reserved, both the original request ID and a new
ID for the same task are refused. Recovery uses the existing journal without
requiring the prepared file. No retry, new memory tier, listener, automatic
acceptance or idle wake-up is introduced. Start/reconcile/cancel return a nonzero
status while completion remains uncertain; inspection still exposes that state.

## Permission and model evidence

The worker uses a read-only filesystem sandbox, restricted network access and
user-routed untrusted-command approvals. It must verify effective external-tool
restrictions before dispatch. Empty configuration overrides alone do not prove
that inherited MCP servers, apps or web search are disabled. Unknown or
unsupported capability responses refuse dispatch rather than weakening this
boundary. No host request for approval is answered automatically.

Declared individual read paths are cooperative task scope, not an operating
system read allowlist. The sandbox and approval settings do not establish caller
authentication. A time/output cap is a local execution bound, not a provider
billing guarantee.

The local `code_mode_host` dispatcher remains enabled for sandboxed shell/file
reads. Disabling external tools must not disable this local execution host.
The installed client feature inventory and an actual read-only worker call
qualify it separately from external-tool isolation.

Configured model/effort echoes are recorded separately from execution evidence.
An echoed model name is not proof of the actual provider model or entitlement.
Sandbox configuration echoes are also distinct from an attempted-write denial
test; report those evidence levels separately.
The first lane does not infer actual-model identity from response prose or make
provider savings claims. It never copies a login, credential or peer MCP binding.

## Recovery and review

`.agents/working/liaison-host-v1/` is a bounded dispatch journal outside durable
repository/global memory. A reservation is persisted before `turn/start`.
Request and task reservations survive liaison board reversal. A lost response,
expired claim or closed view is not permission to run the task again.

`inspect` observes retained state. `reconcile` reads the existing thread without
creating another turn. `cancel` requests interruption of that existing turn;
once a turn is dispatched, only a matching terminal interruption confirms
cancellation. A prepared request can instead be cancelled locally before its
dispatch reservation is made. Unknown history,
a lost thread identity, conflicting state or unsupported recovery remains visibly
unresolved. Do not delete reservations or repair the journal by guessing.

Completion is a host observation, not board acceptance. `review` exposes only a
complete bounded result with current source/task bindings; stale, sensitive or
inconsistent results are refused. The caller still reports and independently
reviews the result through the existing board. No result is promoted to memory
or accepted automatically.

## Viewer direction and qualification

The authorized Super Pleb inspection identified useful public activity
projection, requested/actual model separation, wrapping/scrolling and
close-view-only behavior. Its task-specific Tk window and private Antigravity
language-server transport are prototype evidence. Neither is copied into this
shared execution lane, and the completed dropdown work is not repeated.

A future shared viewer follows `docs/OWNER_DESIGN_PREFERENCES.md`: polished modern
modular glass with readable opaque content, or a coherent circa-1997 direction.
It must show task origin and lead separately, honest connected/unverified state,
waiting/running/done/error/cancellation state, and unknown actual-model evidence.
Private reasoning, credentials and unrestricted provider output cannot become
public activity rows. Closing a viewer must not silently mean cancelling work.

The current Linux tests cover real concurrent dispatch, a command approval wait
and caller result review. The local recovery fixtures cover loss of the station
process at the durable reservation and dispatch boundaries. Recovery after
arbitrary provider loss, real Windows execution and authenticated paired
machines require target evidence.

## Historical qualification: 9 October 2026

On 9 October, a real Codex turn reached running state and was interrupted through
its original connection. Only the matching terminal `interrupted` event established
cancellation. A second real turn completed, then the qualification harness
deliberately closed the owned transport before delivering its completion to the
host. A fresh connection read the same persisted thread and sole turn, recovering
the exact 33-byte answer without another `thread/start` or `turn/start`.

The retained receipt (archived local recovery record: `.codex/recovery/20261009T-liaison-live-recovery/receipt.json`)
and independent review (archived local recovery record: `.codex/recovery/20261009T-liaison-live-recovery/independent-review.json`)
verify immutable duplicate refusal, unchanged selected settings/source hashes,
preserved earlier tasks and a closed qualification session. This proves active
cancellation and lost terminal delivery recovery under those conditions. It does
not establish actual Codex recovery after the Python coordinator crashes or
mid-turn process loss. These accepted live proofs were not replayed for the
later source repair.

The coordinator-crash source receipt (archived local recovery record: `.codex/recovery/20261009T-liaison-crash-recovery/receipt.json`)
adds a per-request operating-system lifetime lock and optional Linux process
birth identity. The existing `reconcile` and `cancel` CLI commands retain their
task bindings. A live coordinator keeps its connection and cancellation intent;
after coordinator loss, takeover requires an available lifetime lock and proof
that its exact app-server child exited. Recovery reads only the saved thread and
turn. It never starts a replacement turn.

Inert subprocess checks kill the coordinator during a turn, observe stdin EOF
and child exit, restart the CLI, and verify the exact existing turn with one
original dispatch. Separate mid-turn child-loss checks preserve reconciliation
state without redispatch. PID reuse, unknown identity, live orphans and cleanup
failure are covered. A legacy PID without birth identity and a still-running
orphan require explicit reconciliation; neither is seized or killed by guessing.
Ordinary non-Linux POSIX execution is preserved, with crash takeover unavailable
where process identity cannot be proved. These are source and inert-process
proofs; actual Codex coordinator-crash/mid-turn recovery and Windows/macOS
execution remain unqualified.

The current installed Antigravity desktop completed that reverse-call test:
its actual conversation/tool records show the owner prompt, eight scoped native
MCP calls, and the exact acknowledged local helper command. Codex returned the
expected 42-byte marker. Independent host/binding and bounded source reviews
passed before board reporting and acceptance. See the
origin receipt (archived local recovery record: `.codex/recovery/20261009T-antigravity-origin-review/receipt.json`)
and board acceptance (archived local recovery record: `.codex/recovery/20261009T-antigravity-origin-review/board-acceptance.json`).
No raw conversation or private reasoning was retained or promoted.

The archived local qualification bundle (`drafts/anisguard-antigravity-reverse-2026-10-09/README.md`)
now contains a completed one-shot run; its IDs and run directory must not be
reused. Reporting cleared the claim, and the host process stopped. The originating
session is still owned by its Antigravity starter and expires at
2026-10-09T05:24:14Z. Codex did not impersonate the starter to close it. A retained
active agenda is not running execution.

This establishes one explicitly initiated current-desktop route. It does not
establish automatic wake-up, caller authentication, a reusable Antigravity
dispatch adapter or any remote/Windows/install gate. Labels remain attestations;
actual provider-model identity and attempted-write behavior remain unknown.
The owner requested the recurring client customization-budget configuration
repair next, after this qualification; the product's coordinator-crash and
portable-host gates remain separate.

## Reusable adapter and actual coordinator-crash proof

The 9 October continuation adds the reusable adapter above; 45 focused adapter
checks and 80 host checks pass together. The accepted task-specific Antigravity
qualification remains preserved. The adapter is shared Python/CLI source shipped
in both package lanes; actual reusable Antigravity-client invocation and Windows
execution require their own acceptance.

One new real installed-Codex task completed with a 38-byte answer. Before the
Python coordinator acknowledged the completed notification, the qualification
killed that exact coordinator process with SIGKILL. After its actual app-server
child exited, a fresh adapter CLI reconciled the recorded thread and sole turn,
recovering the exact answer. Initial traces show one `turn/start`; recovery traces
show `thread/read` and no `thread/start` or `turn/start`. Original and rotated
request IDs are refused. Earlier board tasks and selected source/configuration
hashes remain unchanged, and the qualification session is closed.

Receipt: `.codex/recovery/20261009T-reusable-liaison-adapter/live/receipt.json` (archived local recovery record).
This qualifies actual coordinator loss at terminal delivery. It does not qualify
arbitrary mid-turn process loss, attempted-write denial, provider-model identity,
billing savings, unattended wake-up, Windows or paired remote machines.


## Selected implementation qualification: 12 October 2026

The supported Linux Codex route delivers a bounded, supplied-evidence text brief
through the installed App Server. Its fresh worker is bound to the canonical
repository, with the requested `gpt-6.1-sol` / `ultra` selection echoed by the
server. External MCP tools, apps, hooks, network access and delegation are
unavailable in that worker. Configuration echo does not prove provider execution
model identity. The caller must review the returned result.

One real task returned a correct 373-byte handoff distinguishing the implemented
preference transaction, Linux fixture results and outstanding Windows acceptance.
Its exact journal readback and immutable duplicate refusal passed. The coordinator
accepted that supplied-text result on the board. Local tool hosting is enabled;
a self-directed source command reaches the retained approval boundary. This adapter
currently cannot forward that command approval, so unattended source-command work
remains unsupported. Cancellation of that waiting turn was acknowledged.

A real interrupted streaming turn exposed a defect: the provider's terminal item
array was empty, losing the already delivered answer prefix. The repaired host
retains bounded `final_answer` deltas for the matching thread, turn and item,
excludes reasoning/commentary streams, and preserves prior completed-snapshot
compatibility. A post-repair real cancellation retained 177 bytes, acknowledged
`turn_interrupted`, terminated the owned process, and marked the partial result
ineligible for successful board reporting.

A separate real coordinator exited with status 77 after provider completion but
before terminal journal delivery. A fresh adapter recovered the exact 34-byte
answer from the original thread and turn after the owned child exited. The trace
contains one initial `turn/start` and one recovery `thread/read`; duplicate
execution was refused. This proves terminal-delivery loss recovery. Arbitrary
mid-turn provider continuation, actual Windows/macOS execution, reusable
Antigravity dispatch, and paired remote hosts retain their separate gates.

The exact private artifacts and preserved failures are in
the selected implementation lane (archived local recovery record: `.codex/recovery/20261012T-selected-implementation/liaison-live`).
They are local qualification evidence and are excluded from public packages.
Existing Antigravity-origin proofs remain historical, and no automatic committee
manager, reciprocal dispatch loop or silent model fallback is introduced.

### 13 November 2026: closed approval is not a live decision

When an unhandled approval exits the first/noninteractive lane, the journal now
uses `reconciliation-required` with `approval_transport_unavailable`, not
`awaiting-approval`. It retains the request hash, method, RPC ID and unhandled
marker, but not raw command details. The dispatch reservation still prevents a
new send. Reconcile only the existing turn; do not answer a closed transport's
old RPC. Existing legacy `awaiting-approval` rows remain readable and recoverable.
The live interactive approval handler is unchanged and still uses
`awaiting-approval` while its owning transport can accept a decision.

This slice used a real Super Pleb/DeepSeek plan, actual Antigravity and Codex
text-only reviews, and direct implementation/testing by Vyer. Provider reviews
are not test execution or proof of the foreground GUI integration. One suggested
packet flag was rejected because it does not exist in the protocol.
