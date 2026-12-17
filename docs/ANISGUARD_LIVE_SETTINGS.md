# Settings during an existing conversation

AnisGuard's canonical native MCP engine captures one immutable project
configuration for each operation. After that engine has been connected, eligible
project changes affect later operations in the same process. An operation already
in progress retains its original snapshot. Opening the frontend first is optional.

## Save, apply, observe

The frontend's ordinary saves store a workstation template. They do not deploy
or rewrite every project. To apply eligible choices as they are saved, select
exactly one project and enable **Live apply to this project** in the existing
workflow panel. Changing the selection turns that scoped option off. Saves and
applications are serialized; a refused application leaves the successful template
save visible and permits a reviewed retry.

Live apply covers workflow, local evidence and typed workstation-context choices.
It does not turn the other saved checkboxes into immediate project or editor
changes. The interface labels the separate actions and their scope. In particular,
**Save choices** never silently applies Antigravity user-profile settings or starts
the scheduler.

The authenticated HTTP interfaces are `GET /api/live-settings?dir=...`,
`POST /api/live-settings/preview` and `POST /api/live-settings/apply`. The Python
backend uses the shared settings module directly. The PowerShell fallback calls
the packaged Python helper; without a suitable Python installation/helper it
reports unavailable. PowerShell transport tests on Linux do not establish Windows
PowerShell 5.1 or actual Windows installation acceptance.

Native MCP clients can use `settings_inspect`, `settings_preview` and
`settings_apply` with their exact bound `repo_scope`. A chat can inspect, request
a patch, review its preview and apply that exact `preview_id` without the frontend.
For example, a patch may contain `context_limit_percent: 30` and
`evidence_selection_mode: "pinned"`. Inspect the acknowledgement of a subsequent
operation to establish which configuration it used. The preview names the one
project file, pre/post hashes, source hashes and expected revision. Application
reuses existing validators, cooperating-writer locks and recoverable file
transactions. Drift requires a new preview. It preserves unrelated keys, memory
and other projects. Recovery restores reviewed file bytes only when current
bytes match the receipt; it does not retract an earlier operation or its answer.
The interface can preview and reverse a listed project-settings receipt. An
unreadable receipt directory or malformed receipt is shown as an inspection
failure; it must not hide the rest of the settings report.

## Saved controls and separate actions

The saved template is shared on this workstation. Applying a template is a
separate action with the project or user-profile targets shown in its review.
Unknown template keys are preserved. Recognised checkbox values must be real
JSON `true` or `false`; the string `"false"` is refused because some consumers
would otherwise interpret it as enabled. Episode retention accepts an integer
or digits from 10 to 100. Invalid existing templates remain on disk and are
reported for repair; AnisGuard does not replace them with defaults.

| Saved choices | Action and consumer |
| --- | --- |
| `cb-aiexclude`, `cb-copilotignore`, `cb-claudemd`, `cb-repomemory`, `cb-globalmemory`, `cb-metadev` | Reviewed Deploy Shield plan for the selected projects. Global-memory enablement is separately visible in that plan; saving the template does not create global memory. |
| `cb-autosweep` | Explicit reviewed scheduler action. Saving this choice does not schedule or start a task. |
| `cb-rotate`, `slider-episodes` | Deployment-time memory archival rotation in the reviewed plan. This preserves older episodes in the archive and does not set native checkpoint capacity. |
| `cb-wsindex`, `cb-localindex`, `cb-watchers`, `cb-symlinks`, `cb-telemetry`, `cb-manualcompletions` | Separate Optimize VS Code review/application for detected editor user profiles. These choices affect profiles across projects; they do not prove that a running editor honoured the settings. |
| `cb-liveenforce` | Separate reviewed editor worker action. Saved intent alone does not start the worker. |
| `cb-aicredits`, `cb-jsscraper`, `cb-globalprompt` | Separately confirmed Antigravity user-profile/rules action. Ordinary template saves and project live apply do not invoke it. |
| `cb-reasoning`, workflow depth and advanced workflow controls | One workflow preference; the compatibility checkbox is derived from depth. Eligible project settings can use the scoped live-apply path above. HeLa process mode still requires reconnection. |
| Local evidence allowance, automatic/pinned selection, continuity cap, typed global-context mode | Template-only saves by default; eligible project values use scoped live apply when enabled. Global-context mode controls requests, while filtering still controls which records may be returned. |
| Codex context preference | Separate saved provider/client preference and explicit supported client action. It is outside project live apply. |

Legacy `cb-globalhook` is validated as a boolean compatibility value. Legacy
`cb-migrate` remains disabled; saving choices does not move the owner's skills.

## When each control takes effect

| Controls | Effective boundary |
| --- | --- |
| Workflow depth, query branches, evidence-gap cycles, default retrieval mode | Next native operation that consumes that preference; depth presets are applied by the shared project validator. |
| Local evidence allowance, automatic/pinned selection, explicit continuity-packet cap | Next applicable retrieval/continuity operation. These are local evidence budgets, not provider context size or token billing. |
| Typed global workflow-context mode | Next operation that requests global context. Exact scope/type filtering remains enforced. |
| Hypothesis frontier, relationship depth, reflection policy, response detail, checkpoint interval, memory-tier policy | Updated guidance on subsequent workflow/bootstrap reads. Host invocation and host use of that guidance remain instruction-guided; no automatic host prompt replacement is claimed. Explicit retrieval tiers remain caller choices. |
| HeLa process mode | Reconnect required for the process mode. A later file/session choice cannot enable learning in a process started `off` or `read_only`. |
| Native retention capacity, worker permission boundaries, provider reasoning effort | Outside this live-apply path. Capacity/permissions remain protected; provider effort must use the provider's supported host controls. |

Changing retrieval breadth or packet capacity does not archive, promote, rotate
or delete memory. No host model selection, provider reasoning effort, automatic
compaction controller or unsupported editor automation is implied.

Precedence is defaults, applied project configuration, validated native-process
session overrides, then supported explicit per-call arguments. Protected process
and scope restrictions apply after those choices. `begin_session` accepts
`session_overrides` for that process; an empty object clears them. Session
overrides replace the named scalar controls, rather than reapplying a saved
project depth preset. They do not alter disk settings or another client. A query's
explicit `retrieval_mode` or `tier` remains explicit. Invalid saved configuration
is reported rather than concealed by a session override.

## Truthful client state

Inspection separates requested changes, saved template/project state and the
configuration acknowledged by each native consumer. Acknowledgements include
the original config SHA256/revision, process/session, operation, consumed mode
and tier, overrides, HeLa mode and executable identity. They are bounded local
evidence under `.agents/working/live-settings-consumers/`, not another memory tier.
The client name is its `initialize.clientInfo` attestation; a PID still existing
is not proof of editor identity or owner usefulness. Inspector coverage and
omissions are disclosed. A disk-applied value alone never proves client use.

Readback now reports three separate observations. `source_state` says whether
the operation's valid source hash matches the current project file;
`operation_state` says whether the operation explicitly succeeded, failed or
did not report a result. `process_observation` reports only whether that PID is
present. For example, a failed operation using the current file is **current
source / failed operation**, not successful adoption. Missing hashes are
**unknown**, even when both are missing. The older `configuration_state` field
remains an alias of source identity for compatibility.

Client startup readback checks the exact project, executable, working directory,
`mcp` arguments, enabled state and process mode. A disabled entry or an index
command cannot count as a matching memory connection. Invalid applied settings
make the report unreadable with a visible reason rather than presenting defaults
as written settings. None of these disk checks establishes editor loading.

The Python reference MCP gateway does not provide this native settings-tool and
acknowledgement contract. Installed clients must bind the canonical native engine
to their intended project. New tool definitions require the host to load this
updated engine once. A new chat does not prove that happened, and there is no
claimed universal host-owned hot-reload command. After it is loaded, eligible
setting changes do not require repeated reconnects or new chats.

## Desktop launch coherence

The maintained Linux entry point is `Workspace-Shield-Pro.sh`. Both inspected
owner shortcuts point to it. It probes the local identity endpoint and compares
a bounded fingerprint of maintained runtime, native and UI bytes. The Python
backend reports its frozen startup fingerprint, so editing files cannot relabel
an already-running backend as current. Mutable settings and memory are excluded
from the build fingerprint.

It reuses a verified current backend. An absent backend can start normally. An
identified stale, same-user, headless backend can be gracefully stopped only
after endpoint identity, PID/start time, exact command/cwd, owned lock and listening
socket agree. It preserves settings and records restart evidence. A visible app,
foreign process, unknown listener or ownership drift is refused; there is no
force kill. The standalone viewer uses the verified same-origin HTTP backend.
Actual Windows desktop fingerprint/restart behavior remains unqualified.

Source/protocol and rendered fixture results are recorded in
`.codex/recovery/20261013T-live-settings/RESULT.md`. The canonical task state remains
T707 in `capability_ledger.json`; actual owner editor/window and Windows/family
acceptance are separate gates.

The 22 October repair and its current verification are recorded in
`.codex/recovery/20261022T-t707-settings/RESULT.md`. This includes the full control
map and exact remaining parent acceptance, rather than counting a passing
component check as completion of T707.


## Connected repositories and Linux engine updates

`connected_scopes` is an explicit list of up to eight existing canonical
repository directories. Review it with `settings_preview`, then apply its exact
preview through `settings_apply`. The same already-loaded MCP tools can then
read those exact scopes on a later request. The app's live-details view shows the
saved values; this build does not have a dedicated repository-link editor.
An ordinary primary binding and all mutation permissions remain unchanged.

Connected operations are read-only, including generated state: no target index,
library database or lineage, conversation catalogue, learning record or consumer
acknowledgement is written. Retrieval uses the target's default `.agents` state;
a caller's external namespace is never treated as target memory. For a target
using its own external namespace, use its separately configured primary binding.
The directory identity is checked across requests, and a removed or replaced
link is refused. An explicit empty/null link patch can remove stale links even
when a target has been moved. Session-only links expire when persisted project
policy changes, so an old session override cannot undo disk revocation.

On Linux, a process that already contains the hot-exec mechanism can adopt an
atomically installed compatible native executable between requests while keeping
its PID, pipes, session identity and validated overrides. Buffered requests and
partial input must be retained before adoption; serial requests alone do not
qualify that behavior. Install only a separately qualified candidate through the
preservation-first build/install path. Arbitrary file replacement is not a
qualification or rollback protocol. Windows does not implement this Linux exec
mechanism, and a pre-mechanism process needs one initial managed reconnect.

HeLa mode remains a startup permission boundary. Hot-exec preserves that
boundary; it does not enable learning in a process started `off` or `read_only`.
This is not an all-settings or all-clients zero-restart guarantee. A newly added
MCP server name still needs the host's supported catalogue refresh; a connected
scope uses existing names instead.
