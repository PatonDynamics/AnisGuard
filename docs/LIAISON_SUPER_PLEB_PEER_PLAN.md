# Super Pleb durable peer: next implementation tranche

Status: source-grounded plan, not an implemented worker or live integration.
Prepared 13 November 2026 after coordinator/admission fixture qualification.

## Why not use the existing foreground route?

In the Super Pleb canonical checkout:

- `apps/desktop/src/main/debug-api.ts` calls the ordinary
  `orchestrator.handleChatRequest`. That method begins by cancelling the current
  stream in `orchestrator.ts`.
- The orchestrator constructor configures module-global workspace state,
  optionally changes process environment, and obtains the singleton conductor.
  Its initialization starts MCP, memory and task-graph services. Creating another
  instance in the same process is not sufficient foreground isolation.
- `index.ts` stops the orchestrator on last-window close and initializes finance
  and desktop services on its ordinary application-ready path.
- `settings-store.ts:loadRuntimeSettings` decrypts all configured secret-setting
  keys and can migrate/write settings. A peer needing one model credential
  should not call that broad function.
- `foreground-journal.ts` has useful atomic-write and effect-recovery patterns,
  but its records track foreground tool calls, not durable peer jobs and the
  once-only provider-send reservation.

## Smallest real end-to-end outcome

An explicitly started, separate Super Pleb worker process accepts one bounded
supplied-evidence reasoning job, durably acknowledges it, executes through the
selected supported provider, and returns the exact saved result. Foreground chat
continues independently. Closing the ordinary window does not cancel the peer.
Tool execution is unavailable in this first slice, not silently delegated to the
foreground application. Full collaborative coding remains a later qualification.

## Required implementation boundaries

1. Add a separate headless Electron entry before normal desktop boot. This keeps
   the app's own supported secure-storage access within Super Pleb, without
   opening windows, finance, global foreground services or debug chat. Verify
   runtime/package launch behavior rather than assuming a generic Node process
   can decrypt the desktop store.
2. Add a read-only selected-provider settings accessor. Read only the permitted
   provider credential and bounded non-secret settings. Do not migrate the
   store, decrypt unrelated search/financial credentials, copy credentials into
   Liaison packets, or log them. Fail explicitly if secure storage is unavailable.
3. Add a dedicated, bounded peer-job journal and versioned control interface.
   Start with local parent-owned process transport, not an unrequested network
   listener or permanent service. Bind repository, source/input hash, exact
   provider/model selection, timeout/output limits, coordinator snapshot and
   approved task identity. Keep requested versus observed model evidence separate.
4. Use an isolated provider runner, not another foreground orchestrator instance.
   Reuse validated message/provider code where its dependencies are appropriate.
   No tools or autonomous subdelegation in the initial supplied-evidence lane.
5. Add the AnisGuard Super Pleb adapter and station provider slot only once this
   actual worker contract passes recovery tests. The adapter must retrieve an
   existing job on uncertain delivery, never resubmit by changing identifiers.

## Journal and cancellation contract

- `accepted`: the immutable request is committed before acknowledgement.
- `send-reserved`: committed under the job lock before provider invocation.
- `running`: provider progress is observed, not merely inferred from a PID.
- `completed`: bounded result and identity are committed before result delivery.
- `cancelled-before-send`: accepted cancellation wins the same lock as send
  reservation, preventing late submission.
- `stop-unconfirmed` / `reconciliation-required`: interruption or lost delivery
  is uncertain. Neither permits automatic resubmission.
- `failed`: a known terminal local failure; retained evidence explains whether
  a provider attempt occurred.

Inspection, result retrieval and cancellation address the original job ID.
Coordinator promotion does not rewrite its identity. A lease or viewer timeout
does not prove the provider stopped. Unknown/corrupt journal or lock state is
preserved and shown, not cleared to make retry appear safe.

## Offline acceptance before any real-provider run

Use inert child processes and disposable stores, not the owner's active profile.
Verify durable acceptance before acknowledgement, duplicate submission refusal,
cancel-before-send ordering, crash before/after provider-send reservation, exact
result recovery after lost acknowledgement, and no provider resubmission after
either side restarts. Check separate foreground/peer workspace and conductor
state, strict input/output bounds, no unrelated credential reads or settings
writes, and refusal of unsupported model/provider selections.

Only then qualify a narrowly authorized real provider job, foreground coexistence,
closing the ordinary window, packaged execution and a leadership transfer across
all three clients. Do not count the journal or fixture tests alone as delivery of
the full cross-application coordination outcome.
