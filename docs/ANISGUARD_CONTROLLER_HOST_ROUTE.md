# Selectable ordinary-work controller route

## Developer qualification and registration: 25 October

Run these tools from `<WORKSPACE_ROOT>`. Replace the uppercase
placeholders with the sealed candidate's absolute path, a new absolute output
path, and the identifiers returned by the tools. Existing output directories and
symbolic-link paths are refused.

```bash
python3 scripts/qualify_context_runtime.py \
  --runtime /ABSOLUTE/SEALED_RUNTIME \
  --output-dir /ABSOLUTE/NEW_QUALIFICATION_DIR
```

The qualifier verifies the sealed manifest and native executable, then launches
the staged host through real MCP stdio with a synthetic repository and `HOME`.
It creates its own history, profiles and task fixture; it does not copy owner
memory or conversations. Its checks cover profile separation and first-turn
binding, invalid scope/handle refusal, compact delivery with controlled history,
unreviewed capture, task-focus cancellation, handle closure and child exit.
This proves staged protocol behaviour under those conditions. Owner-client
loading, real Windows behaviour, learned-model usefulness and owner acceptance
require separate evidence.

Keep the complete output tree, including failed runs. `qualification.json` binds
the runtime, manifest, native executable and retained evidence by hash. Protocol
failure produces a failed receipt and a nonzero exit, with bounded progress and
failure evidence. Runtime/output validation can fail before a receipt exists.
The fixture and evidence remain on disk; successful child exit is not a claim
that the run leaves no files behind.

The registration tool previews three existing routes: workspace
`.codex/config.toml` (`anisguard-experimental-controller-host`), user
`~/.codex/config.toml` (`anisguard`), and workspace `.vscode/mcp.json`
(`anisguard-memory`). It requires a passing qualification with the exact check
set and verifies the candidate and evidence hashes again before applying.
Use `preview --workspace-controller-only` to replace just the workspace
controller. The three-route preview also accepts independently installed
starting runtimes after checking each selected binding and repository scope.

```bash
python3 scripts/manage_context_registration.py preview \
  --runtime /ABSOLUTE/SEALED_RUNTIME \
  --qualification /ABSOLUTE/NEW_QUALIFICATION_DIR/qualification.json
sha256sum /ABSOLUTE/RETURNED_PREVIEW_FILE
python3 scripts/manage_context_registration.py apply \
  --preview-id RETURNED_PREVIEW_ID --preview-sha256 SHA256_OF_PREVIEW_JSON
python3 scripts/manage_context_registration.py inspect \
  --preview-id RETURNED_PREVIEW_ID
python3 scripts/manage_context_registration.py reverse \
  --preview-id RETURNED_PREVIEW_ID
```

For an authorized change, review the returned targets and hashes, then apply
that exact preview. Recovery is stored under
`.codex/recovery/context-registration-v1/PREVIEW_ID/`. The mode-0600 preview
contains complete before/after bytes of every selected configuration file.
Recovery directories use mode 0700.
Target file modes and unrelated settings are preserved, and drift is refused.
Writes are atomic per file, with a durable receipt before the first replacement;
the three-file operation is not atomic as a whole. For a `pending`, `applying` or
`partial` receipt, inspect first, then resume the same `apply` or use `reverse`
against that transaction. A reversal also supports interrupted reverse states,
preserves displaced bytes and refuses unexpected live content. Applying a
registration does not reload an existing owner client or establish its acceptance.
Earlier runtime and delivery receipts below remain historical evidence.

### Repaired registration on 11 November

The 1 November assessment-indexing repair replaced the native binary inside
the frozen controller bundle. The raw native process reached readiness, while
the frozen controller rejected the changed hash during MCP initialization.
A new sealed runtime passed qualification, and a workspace-only transaction
switched the controller binding. A fresh installed Codex App Server started
from the Desktop directory and opened an exact-workspace ephemeral thread. It
loaded all 15 controller tools and returned an ordinary controller packet over
that thread's MCP connection. The packet omitted the implementation file
requested by the probe. Automatic invocation, final-answer usefulness and
loading into previously open desktop chats still require direct evidence.
See the [repair evidence](../.codex/recovery/20261111T-owner-build-audit/REPORT.md).

### Automatic chat startup on Linux

The Codex `UserPromptSubmit` hook calls the normal controller before the model
receives the submitted prompt. It binds the host session, turn and exact
workspace, verifies the compact packet, and closes its temporary controller
context. The controller suppresses new episode capture for that request.
AnisGuard can still refresh indexes or recover an earlier pending transaction.
The Codex client requires its own hook trust review before enabling delivery.

In Codex Settings, review the project hook labeled **Loading AnisGuard workspace
evidence** for the `UserPromptSubmit` event. Give each new Codex hook a clear
`statusMessage` that describes what it does. Codex shows this text beside the
hook number during review. Changing the label changes the definition hash, so
Codex will ask for a fresh review if the hook was already trusted.

Antigravity can call the same adapter through `SessionStart`. That event
provides a conversation ID and workspace paths. The adapter requires one
matching repository. If the event omits the prompt, the installed CLI route
can read the first fresh user input from the exact conversation artifact under
its configured data root. The hook verifies the event's artifact directory
and falls back to native session bootstrap when that evidence is unavailable.
A bootstrap without history reports the missing evidence.

Use `hook_argv` in `scripts/prepare_context_runtime.py` to derive a command
from a verified sealed runtime. The command pins the launcher inputs before
executing them. The adapter wraps retrieved text as escaped evidence and caps
the final injected context at 16 KiB. A scoped failure emits a short status
and leaves the client able to continue.

The installed Codex CLI delivered a known source line and a separate history
marker to a loopback Responses endpoint with the exact reviewed runtime.
The endpoint intercepted both requests before model execution. A fresh
installed App Server independently loaded the repaired controller and listed
the workspace hook as requiring trust review.

A signed-in Antigravity CLI 1.4.2 fixture used the first input from the exact
CLI conversation artifact and returned the marker from the scoped project
source. Desktop-shaped and absent-artifact controls fell back to the history
path. Signed-in desktop delivery and later CLI turns still require direct
qualification. [CLI current-request evidence](../.codex/recovery/20261111T-owner-build-audit/antigravity-runtime/cli-startup-source-candidate/SURFACE-LIVE-RESULT.json)

## Promptless startup and selective archive reads

Antigravity's promptless startup passes the canonical project path to the native
MCP process. It retries once when the sampler confirms that a live process owns
the cache lock. Both attempts share the original timeout. If history remains
unavailable, the hook can return the verified project foundation with a bounded
notice. A lock with unknown ownership is never retried or removed by this flow.

On an eligible unchanged Linux archive, conversation ranking can reuse
authenticated offsets, role and turn metadata, and keyed hashes of terms. The
cache stores no transcript or request text. The sampler checks the current file
identity and each selected record's hash. It stops decoding once it has read
the last selected record in that archive. Selected archives can use up to
four concurrent readers. The total decoded-byte allowance is reserved before
starting them, and the sampler retains the original selection order. On Linux,
a bounded system zstd stream can read these prefixes in-process. The existing
zstd command remains available when the system library cannot read a prefix.
Ranking interprets timestamps without a time zone as UTC and preserves the
source timestamp in the excerpt. History review, ambiguous exact phrase
scoring and missing or changed proofs use the full bounded reader. Extra
performance diagnostics are included only when they fit after selected
evidence.

## Source-library filtering: 23 October

The fresh ordinary-host route now accepts `request.host_context.active_path`
as an exact repository-relative source path. In Automatic mode it asks the
existing source library for a compact path/hash scope, then filters native
source candidates before ranking. Reviewed observation locators and later
re-planning pass through this same boundary; they cannot pull an unrelated
file into the source packet. Conversation background remains separate from
the raw current search question.

Off retains legacy controller retrieval. Manual leaves source fetching to
explicit library queries. Automatic with no valid active file, current graph
or compatible native capability withholds source and explains the gap while
preserving memory recall. Library operations remain POSIX-only; reading an
Off setting does not require those operations. Windows fallback and the
frozen desktop launcher have not been qualified by this work.

The packet's `untrusted_source_library_scope` section reports eligible,
acquired and delivered paths separately, including page and manifest
omissions. Verified connections can expand the normal ten-file allowance;
the user's candidate and packet-byte limits remain hard bounds. A fetched
path or a delivered excerpt does not establish use, correctness or learning.
Top-level host metadata omits the full path map so it is not injected twice.

The source implementation and private native candidate passed 423 tests plus
3 subtests. The strengthened non-empty emitted-body checks passed seven real
integration cases. A fresh MCP stdio host on this actual repository passed two
Automatic turns and live Manual/Off changes on one handle; every saved
unreviewed packet matched delivery, and the original repository settings were
restored byte-for-byte. The existing chat/native binding was not switched.
See `.codex/recovery/20261023T-controller-library-filter/RESULT.md` for exact
source identities, measured times, the corrected verification-script failure,
and open parent acceptance. Next: the existing reviewed native filing loop.

## Optional task guidance: 22 October

Task guidance is a choice, separate from ordinary source retrieval and memory.
The Work Plan offers three saved defaults for its exact repository:

- **Off:** skip the automatic current-task lookup and plan-step advice. Plans
  and progress remain available for manual viewing. Normal code questions still
  retrieve source evidence.
- **Reference only:** show the applicable current task and return point as
  information, without directing work to its next step.
- **Linear guidance:** suggest the current plan's next action as a return point.
  The user's current request takes priority. This mode does not grant permission
  to execute a task or override repository constraints.

The existing default is Linear guidance. Changing the saved default uses
**Review change**, **Apply reviewed choice**, then a fresh saved-value readback.
**Undo saved change** restores the receipt's previous value only if the file has
not changed since. Other controller choices and all plan files are preserved.
The PowerShell fallback reports this control unavailable; it does not pretend to
change the Python controller. Source and package checks do not prove Windows use.

Within a conversation, the user can say “Turn task guidance off for this
conversation”, “Use reference-only task guidance”, or “Use linear task guidance”.
The host calls `controller_task_guidance` with the existing conversation handle,
client and exact repository. `off`, `context`, and `linear` set only that
conversation; `inherit` removes only its task-guidance override. The effective
setting and its source are returned. A one-turn `task_guidance` override lasts for
one request; other conversation controls are preserved when returning to the
repository default. A named research preset does not bypass this task choice.

No reload is needed between changes in an updated, running controller. An older
already-loaded host must first load this updated tool and consumer once. The Work
Plan states that current host loading is unverified; its copied chat command is
not a claim that the current conversation changed. The app's saved default is
read on the next request unless a conversation or one-turn choice overrides it.
In-flight requests retain their already-acknowledged setting.

The runtime also preserves both parts of a mixed request such as “What is the
current task, and how does context_controller_host.py work?” It supplies task
context alongside source evidence rather than replacing the code question with
a status update. Missing change-rationale evidence remains an explicit gap.

The saved mode uses the existing receipt-bound control store. It is stored in
the control record's outer `task_guidance` field and normalized into the new
effective profile. The actual pre-change strict profile reader can still read
that record, so merely saving this preference does not break an older reader.
The API applies only a mode change after re-creating the exact reviewed preview
from current state. It stores no pending preview in process memory and refuses
drift. This works across an app-server restart.

See [the control-path result](../.codex/recovery/20261022T-task-guidance/RESULT.md)
for HTTP, same-handle stdio, rendered controls, preservation and review evidence.

## Current task and foreground repair: 22 October

For an ordinary “ok lets continue” or current-status request, the controller now
reads the canonical task and its next action directly from the repository before
saving the delivered packet. A task-reader function appearing in search results
is no longer a substitute for the task itself. Explicit task references in action
IDs, summaries and details are matched to the current task. An action referring
to several tasks is left unresolved rather than silently selected. Expired,
paused, completed, contradictory or interrupted frontiers are unavailable.
A brief continuation can end with an acknowledgement such as “I've approved
the hook”. The acknowledgement leaves the wording and source ranking intact.
Requests for a saved next action read the task record. Settings are read when
the request separately calls for settings or live runtime evidence.

The current question and background have separate typed fields. A question about
partial writes keeps that intent even when the background discusses conversation
context. For the nested form, `request.text` must equal either the foreground or
the exact labelled combination of the foreground and context; conflicting forms
are refused. The supplied text is preserved unchanged. The established flat host
form remains supported. This `request.host_context` is separate from the outer
`host_context` used for execution identity.

The task section is bounded, marked as untrusted repository evidence and checked
against the task ledger and frontier hashes again before delivery. It discloses
truncated acceptance and omitted details. Missing evidence, a changed source or
an insufficient packet allowance remains an explicit gap. The delivered packet
is saved exactly as emitted, without converting its task facts into reviewed
memory or claiming that the plan makes semantic sense.

Controller captures and runtime files under `.agents/experimental-controller/`
are excluded from ordinary source search in both new and existing indexes. This
prevents the controller from citing its own old answers as current code. Explicit
scoped file inspection remains available, and no capture is deleted. The Python
provider also rejects such candidates from an older native executable.

A fresh stdio host against the actual repository delivered T708 and its correct
next action on two turns using one handle. The first complete call took 4.52
seconds, including startup; retrieval and capture took 0.112 seconds. The warm
follow-up took 0.110 seconds overall. Both packets matched their stored episodes,
the handle closed and the child exited cleanly. These two status requests are a
narrow delivery check, not a comparison with general source retrieval or proof of
natural usefulness. The installed MCP configuration and native executable were
unchanged. This source repair still needs adoption in the owner's active client;
reviewed correction/transfer and the full T708 usefulness gate remain open.

Evidence: [T708 result](../.codex/recovery/20261022T-t708-context/RESULT.md) and
[actual stdio report](../.codex/recovery/20261022T-t708-context/delivery/20261022T024902Z/REPORT.json).

## Current context-selection repair: 21 October

The overall goal, current major step and exact evidence question must remain
connected. They do different jobs. The whole request, project purpose and
constraints stay available to the controller and memory searches. A concrete
question determines which code and test answer it; unrelated background cannot
outvote that question. A terse follow-up such as "explain the same path" uses
the bounded current-task context to recover the subject and behavior.

This repair also checks the evidence that actually reaches the assistant.
A located source excerpt must include the requested line. A located Python test
must include its definition and every direct assertion; an unrelated same-file
test, a pointer, an omitted body or one assertion out of several cannot close
the requirement. Tests in other languages without a supported locator retain
generic retrieval with no claim of semantic sufficiency.

The exact earlier failed question, with its same task background and no line
hints, now delivers the write loop and all relevant ShortWriter test facts on
two same-handle calls through a fresh actual MCP adapter. Retrieval plus durable
recording took 1.14 seconds and 0.29 seconds. The first call also needed separate
startup and preparation; its whole tool call was 8.59 seconds. Cold native
startup was 6.07 seconds and still misses the five-second target.

The code and focused checks are qualified: 54 engine checks and 40 controller/
host checks pass, with independent source review. This existing owner connection
still holds the prior Python imports. Reload its VS Code window once to load
this newly edited selection code, then verify the exact question and a related
follow-up here. No computer reboot, native replacement or config change is
needed. Reviewed correction transfer and natural usefulness remain open.

Receipts: `.codex/recovery/20261021T-decisive-test-selection/`, including the
source receipt, core review, and `delivery/run-20261021T010932Z/REPORT.json` plus
`ROOT_INDEPENDENT_READBACK.json`. This is bounded engineering evidence; it does
not establish that every context error is solved or that personal learning is
complete.

## What this changes, in plain English

MCP is the connection through which the coding assistant calls AnisGuard tools.
Both routes use that connection. The established `query_memory` tool searches
repository code or saved memory and returns relevant passages. It already has
repository boundaries, freshness checks and an optional learned-association
search; it is more than a simple word search.

The experimental controller adds a process around evidence retrieval. It takes
the current job and relevant conversation context, identifies evidence it needs,
can search for several kinds of evidence, checks what came back, and returns a
packet showing both useful passages and remaining gaps. A conversation handle
keeps follow-ups attached to the same controls. It also records the request and
result for later review. Recording a result does not automatically teach the
system a new personal rule: learning from a correction requires review.

For example, when a setting appears broken, a useful answer may need the saved
setting, the code that consumes it, a relevant test, and evidence that the
running client loaded the change. Finding the code alone cannot establish that
all four are working. The controller can report missing evidence; the coding
assistant still has to judge and verify the actual result.

The 21 October delivery runs used the repository-default rules. Most optional
methods, including graph and feedback learning modules, were disabled. A feature
existing in the source does not establish that it was active, or that it improved
an answer. These runs prove bounded delivery and capture, not generally better
answers or completed personal learning.

The 10.45-second changed-source run below is a historical measurement of the
prepared-index lifecycle before the 21 October source-authoritative startup
change:

| Work performed | Measured time | Meaning |
| --- | ---: | --- |
| Detect changed source | 0.38 seconds | Notice that the lookup data is stale. |
| Refresh and prepare | 7.72 seconds | Rebuild the lookup structure and wait until it is ready. |
| Retrieve, check and record | 2.34 seconds | Collect evidence, check it and durably record the result. |
| Whole engine request | 10.45 seconds | Includes the work above and small overheads. |
| Later warm follow-up | 1.31 seconds | Reuse prepared lookup data when the source has not changed. |

The 1.32-second preparation wait is already inside the 7.72-second refresh;
the 0.31-second recording time is already inside retrieval. Do not add them
again. These figures describe the old cache-save path and must not be presented
as current startup behavior. The warm and changed-source figures are both controller measurements,
not a comparison with established retrieval. They also exclude the assistant's
later answer-writing time. A fair live comparison must state the question,
source state, active settings and whether it measures one part or the whole tool
call. One timing sample cannot establish a general speed or quality advantage.

### Live comparison on 21 October

One question asked for the partial-write implementation and its specific tests.
Sequential whole-tool measurements were 2.80 seconds then 15.41 seconds for
established source retrieval. The controller took 9.44 seconds in total,
including 7.65 seconds refreshing the lookup data, then 0.33 seconds on its repeat. These are single setup/repeat samples, not a general speed
ranking: the routes use different native builds, settings and output limits.
Established packets were about 40 KB; controller packets were about 7 KB.
No intentional source edit occurred between the repeats, but internal search
state was not controlled. Bytes are not billed tokens.

The more useful finding concerns completeness. Established retrieval returned
the five-byte-write and flush tests but missed the implementation loop. The
controller returned that loop but selected an unrelated test about host context.
Neither supplied every decisive passage. The controller's own sufficiency flag
remained false. The follow-up section below records the repair and its new
same-handle acceptance; natural usefulness and owner-window delivery remain
separate checks.

At that earlier checkpoint, the owner chat loaded the preparation/capture
repair and delivered across a saved/read-back memory update on the same handle.
That reload was before the final context-selection source and test changes, so
the current owner window needs one more reload. A computer reboot is not needed.
Owner-window acceptance remains open for decisive evidence and reviewed
correction transfer. Receipts and the comparison are in
`.codex/recovery/20261021T-plain-english-comparison/`.

### Same-handle follow-up repair on 21 October

The first same-handle follow-up still chose a test about context binding. Its
foreground question asked about zero or invalid `writer.write` counts, but a
file path carried from the previous turn added the words `context` and `host` to
test-name ranking. The selector now keeps that path for locating the test file
and removes its words from the function-name search.

The owner-shaped follow-up now returns the write call, the exact-type check, the
numeric progress limit, the `delivery_failed` branch and the later successful
`response_flushed` branch. The test forces six bad return values: zero,
negative, missing, text, boolean and too large. For each value it checks that
the adapter raises its write-progress error, no `response_flushed` event appears
and `delivery_failed` is the final event.

This passed through a fresh stdio adapter on one handle. Retrieval and capture
took 1.07 seconds for the first call and 1.22 seconds for the follow-up, both
within the 2.5-second limit. The complete first call took 8.54 seconds because
native startup took about 6.12 seconds; startup is measured separately from the
2.5-second retrieval/capture limit. Both emitted packets matched their saved
episode records, the child exited cleanly, and production native/config hashes
were unchanged. Exact packets, timings, IDs, hashes and event records are in
`.codex/recovery/20261021T-decisive-test-selection/delivery/followup/run-20261021T014816Z/REPORT.json`.

The engine-test fixture also stopped reusing an Oct 19 native helper after its
Oct 21 source and headers changed. It now rebuilds a stale helper in pytest's
temporary directory without overwriting the preserved recovery binary. The
default combined engine/host test command passes all 83 tests.

## Technical route and contract

`context_controller_host.py` exposes the experimental personal controller as a
separately named stdio MCP server. It does not replace the installed production
AnisGuard MCP or change production defaults. When attached, its MCP initialize
response supplies server-wide instructions and its tool description tells the
host to call `controller_run_turn` before answering each substantive coding or
repository-work request in this workspace, even if the user does not mention
AnisGuard. Codex uses server instructions alongside tool metadata. This reinforces
the invocation request but remains model-guided: the MCP server cannot force a
host call or read the host transcript. The host supplies the current user
request and a small set of relevant task, conversation, purpose, and correction
observations; the owner does not fill in a second request form. The caller may
supply only context already present in its active conversation.

The one-call operation accepts a small host turn: the current user wording and
short project purpose are required; bounded conversation, active-task and
frontier context are optional. The adapter binds the canonical repository from
its `--repo` argument, uses the named Codex client identity, and creates the
validated request ID and schema fields. The host also supplies its actual active
workspace as top-level `repo_scope`. Missing, noncanonical or mismatched caller
scope is refused before opening a handle, retrieval or capture. This caller
assertion does not independently authenticate the host's operating-system cwd;
it prevents the registration's own root from silently substituting for it.
The owner does not enter a second form.
The adapter opens a scoped controller handle on first use or reuses the handle
supplied for that same host conversation, runs with the frozen effective
configuration, and returns the emitted packet with its acknowledgement,
provenance, and handle. If dispatch or host-side packet validation refuses a
first turn, the adapter closes the handle it just opened. A refused turn using
a caller-supplied conversation handle leaves that existing handle available.
Candidate bodies and internal traces stay behind the inspection route. Captured
outcomes do not become reviewed personal policy automatically.

The host call shape is:

```json
{
  "repo_scope": "/absolute/active/caller/workspace",
  "request": {
    "text": "the current user request, unchanged",
    "project_purpose": "the concise purpose already known to the host",
    "conversation_context": "optional relevant prior turn",
    "active_task": "optional current task",
    "frontier_context": "optional current work boundary"
  }
}
```

Both `repo_scope` and `request` are required at the tool boundary. Optional context is labelled
and appended to the current wording under the same 12,000-character validated
request limit; overflow is refused, never silently clipped. The host can also
pass reviewed exact-scope observations, constraints, task ID, or structured
meaning when those are already available. Current task/conversation text is not
relabeled as reviewed memory.

The workspace host uses the stable client identifier `codex:workspace-shield`;
the returned handle scopes controls and conversation corrections to one host
conversation. If the handle expires or the MCP process restarts, make one fresh
call without the old handle to open a new conversation context.

An explicit owner correction can be previewed against the emitted `episode_id`
and the same conversation handle. The preview displays the proposed meaning,
scope, and version change. `controller_correction_apply` accepts only that live
host-process preview and requires the owner approval path; it is not
pre-approved in Codex. `controller_correction_reverse` requires the recorded
post-version and an explicit owner request. The route does not promote an
unreviewed capture automatically.

## Explicit Codex selection

Add this as a separate entry in the exact Codex user's `~/.codex/config.toml`
only after reviewing a fresh preview and confirming the target. Keep the
existing `mcp_servers.anisguard` entry intact. Select a current-source native
binary whose hash and build receipt are known. The example uses the existing
experimental runtime path. Its name records its origin, not its current build:
check the latest promotion receipt and the running executable hash before use.
The 21 October recovery receipts are under
`.codex/recovery/20261021T-programme-recovery/runtime/`.

```toml
[mcp_servers.anisguard-experimental-controller-host]
command = "python3"
args = [
  "<WORKSPACE_ROOT>/context_controller_host.py",
  "--repo",
  "<WORKSPACE_ROOT>",
  "--native",
  "<WORKSPACE_ROOT>/gem-core",
]
startup_timeout_sec = 20
tool_timeout_sec = 75
default_tools_approval_mode = "prompt"
required = false

[mcp_servers.anisguard-experimental-controller-host.tools.controller_run_turn]
approval_mode = "approve"
```

The route pre-approves only `controller_run_turn`, which performs scoped local
retrieval and leaves each learning capture unreviewed. Other controller tools
keep the host's prompt behavior.

Codex reads MCP tools when it creates its host session. A configuration change
therefore needs a fresh client process/session before the new tool can appear.
D11 added this optional route to `~/.codex/config.toml`. On
21 October the actual owner chat loaded and called the repaired experimental
route; its loaded native identity and delivery receipts are recorded above.

## Host use and evidence limits

When the named route is present, the host calls `controller_run_turn` with the
active request and short project purpose, plus relevant bounded context it
already has. The agent uses the returned packet and cites its source spans in
the work, retaining the returned handle only for that host conversation. A
successful MCP response proves protocol delivery;
useful ordinary-work evidence also requires the actual host to load the route,
the intended working conversation to receive the packet, a relevant correction
to affect a later request, and owner-visible use. A Lab form, source fixture, or
protocol test does not establish those later outcomes.

On 2026-10-20, the active Codex session successfully called the existing exact-
scope production `begin_session` route and received the current conversation
packet. The same session did not expose the experimental controller tools, and
at the time of that phase-3 observation, the current Codex user config contained
only `mcp_servers.anisguard`. The later D11 final verification records the
configured route in `.codex/recovery/20261019T-continuity-system-audit/repair-receipts/phase-28-controller-host-config-preview/D11_FINAL_VERIFICATION.json`.
This is live evidence for the production continuity route, not acceptance of the
experimental controller route. An earlier ephemeral installed-Codex CLI proof
did invoke the experimental controller for one authored task, use its packet in
the answer, and reuse the conversation handle for a follow-up. That proves one
bounded actual-host delivery path; it does not prove persistent client
attachment, natural-task usefulness, or owner acceptance. See `HOST3_PROOF.json`
and the phase-3 host observation receipt.

D14 later verified a fresh installed Codex CLI process invoking
`controller_run_turn` twice on one conversation handle after clarifying the
model-facing observation schema. The retained receipt is a filtered event
summary; raw CLI events and tool arguments were not retained. This proves
fresh-process invocation and handle reuse only. It does not establish the
owner's desktop process loading the route, packet/source-span use in an ordinary
owner task, or reviewed-correction effect in a later owner turn. See
`.codex/recovery/20261019T-continuity-system-audit/repair-receipts/phase-31-d14-controller-host-verification/D14_HOST_VERIFICATION.json`.


## Execution identity and delivery measurements

Each `controller_run_turn` result now includes `execution`: one adapter-route
session ID, one new invocation ID per actual tools/call, the MCP request ID,
controller request ID, conversation handle and captured episode ID when one
exists. Optional `host_context` supplies the real host `session_id` and `turn_id`
when available. These are caller labels; the adapter cannot infer them from
prompt text. Related follow-ups still pass the returned `context_handle`.
Identical prompts, repeated host turn labels and repeated MCP request IDs do not
cause implicit deduplication or automatic retries. Count invocation IDs and
correlate episode IDs before diagnosing duplicate capture.

For a reproducible new-process probe, append `--events` and a new file path
inside this repository to the adapter's ephemeral launch arguments. This
metadata-only JSONL artifact records invocation start, opened/reused context,
controller start/completion/failure and response flush/failure. It contains no
prompt bodies, candidate bodies or emitted evidence text. It refuses an existing
file or foreign/symlink path. The existing explicit `--audit` option remains a
separate full-content diagnostic. No persistent hook or client configuration is
installed by these options.

`host_timings_ms` separates context opening (including lazy engine startup on
first use), controller dispatch and packet validation/response preparation.
`startup_ms`, `learning_preparation_ms`, capture and
request end-to-end timings retain their engine scopes. `stage_timings_ms` emits
only stage names and durations; private trace details stay in the Lab. These
measurements overlap and must not be blindly added. The event log measures JSON
serialization and stdout write/flush separately. A successful flush proves the
adapter wrote to its host transport; actual host receipt, source use in an answer
and owner acceptance require their own evidence. A failure response includes the
invocation correlation in `error.data.execution`; a failed write never records a
successful flush. Existing processes keep their loaded Python code, so these
changes require a fresh adapter process for verification.

A changed source snapshot triggers at most one rebuild from current source
before the original request is rerun. Rebuilding and verifying the replacement
share a separate 60-second lifecycle cap; the prior native process remains available
until the replacement is verified and ready. A failed replacement is refused,
without emitting stale evidence or replacing the last good process. A second
source change during the fresh run is refused rather than looping.

The request deadline still starts when the engine receives the turn and covers
queueing through durable capture. The 2,500 ms retrieval target measures native
evidence work plus capture after local personal-context setup. `queue_ms` and
`personal_context_ms` report their own earlier phases; `source_drift_detection_ms`
and `source_refresh_ms` report a stale-source retry separately. On a drift retry,
the retrieval timer starts again after the fresh index is ready.
`controller_run_total_ms` covers the whole engine operation, and the outer
`host_timings_ms` includes adapter work too. A several-second refresh is not a
2.5-second retrieval-and-capture result. Cold startup, retrieval, and capture
must remain separately visible. The exact generated conversation
catalogue and compaction owner-event metadata are excluded from evidence;
curated memory and the active working frontier remain indexed and guarded.

Existing owner sessions must load the repaired Python adapter before this
lifecycle is active. A new fixture or worker process does not establish that
an already-open owner conversation loaded it. Retain the acceptance task as
open until that host demonstrates delivery after a real source/memory change.

Metadata event-write failures are reported through `event_recording` and stderr;
they never discard a controller result or retry a captured turn. A late log
failure can occur after a response was sent, so a missing log event is not proof
that execution or delivery did not happen. Full transport writes are completed
before a successful flush event is recorded.


The repository entry rule now asks the host to make the ordinary controller call
immediately after exact-scope session/status checks, before reading source,
searching or delegating, including read-only questions and follow-ups. The MCP
initialize instructions and tool description carry the same order. Listed
deferred namespaces count as available and require tool discovery. Failure is
reported once and authorized work continues from available evidence. This is
still instruction-guided behavior: the adapter cannot intercept a host that
never invokes it. A retained two-turn app-server probe on 20 October completed
ordinary source work without selecting the previous before-answer route; that
failure remains evidence rather than being reclassified as delivery.

### Reviewed Core avoidance rules

An approved HeLa promotion into Core Memory can carry one typed avoidance rule
in its summary. Write the summary as one line, for example
`[NEGATIVE CONSTRAINT] {"text":"Avoid the previous fallback that skipped verification","conditions":{"words_any":["verification"]}}`.
The optional `supersedes` list contains HeLa candidate IDs for older rules.

Ordinary controller turns check the latest scoped review receipt and its
SHA-256-bound snapshots. Only unchanged approved records that apply to the
current request enter the **Negative constraints / do not repeat** section.
An unresolved condition, superseded or reversed approval, missing receipt, or
changed record suppresses delivery. The current owner request retains authority.
Plain Core notes and historic conversation excerpts remain reference material.

## Mini companion

Open **Mini companion** from the Active Project toolbar. It can stay docked,
open in a small browser window, or collapse to its title and controls. The
Python desktop backend shows the most recent scoped startup-hook observation
for each supported client. **Context ready** means the hook prepared a
verified response. The meter measures the conversation evidence section and
its own byte limit. It covers neither the whole provider prompt nor billing.
A recent preparation observation provides no signal about whether the model
is still working.

On Linux, an eligible hook can save a private local observation containing
only the exact workspace, client, completion state, time and measured counts.
The view expires observations after two minutes. The hook gives the optional
write a bounded wait so slow status storage cannot delay delivery. The local
HTTP read uses the app's existing loopback and token boundary. The PowerShell
fallback has no observation feed for this prototype.

## Evidence format and station activity in the desktop

Choose **Standard** or **Token Saver** under **Context & Work**, or in the
third card of **Initialize Context**. Review the proposed change and click
**Save evidence format**. The wizard saves to the project named at the top of
that wizard. The main console saves to its Active Project. Saving records a
repository controller receipt. The next compatible controller request reads
the saved choice. Token Saver changes the local evidence format. The separate
conversation budget controls how much earlier conversation is selected.

The Mini companion reads a compact view of Liaison Station using the same
snapshot as the native floating viewer. It shows the number of active
objectives and up to three worker summaries. On Linux with a desktop display,
**Open native floating view** opens the existing viewer for the same project.
The PowerShell fallback reports the companion feed and evidence-format setting
as unavailable.
