# Save, review and compact in this Codex VS Code installation

Verified 12 October 2026. **The explicit workflow is supported. The automatic
AnisGuard controller is currently detached and has not passed client timing
acceptance.** Those are different claims.

## The supported workflow

1. Curate a factual checkpoint of the current goal, owner corrections, verified
   results, unresolved work, constraints, evidence and next action in this chat.
2. Call the scoped AnisGuard checkpoint tool. Require a saved/duplicate
   acknowledgement and read back the actual complete record, including its next
   action. Review it against current evidence; correct stale content before
   proceeding. A successful MCP transport or echoed query is insufficient.
3. Finish the turn. Invoke `/compact` in the **same** Codex chat while it is idle.
   Recover the checkpoint and reconcile the newest owner message afterward.

Saving and factual review happen before compaction. The agent does not have a
callable tool for compacting this attached IDE thread. A terminal process cannot
substitute another thread for it. No compaction was triggered by this audit.

OpenAI documents [`/compact` in the IDE](https://learn.chatgpt.com/docs/ide/slash-commands).
The installed webview routes the current conversation ID to
`thread/compact/start` and disables the action while a response is in progress.
The [app-server documentation](https://learn.chatgpt.com/docs/app-server)
distinguishes the immediate empty acknowledgement from the later compaction
completion event; acknowledgement is not completion.

## What a hook can do

The [official hook contract](https://learn.chatgpt.com/docs/hooks#precompact)
supports a synchronous `PreCompact` callback for manual and automatic compaction.
Its explicit `continue: false` response stops before compaction. The running
extension's generated schema contains `preCompact` and `postCompact`, so this
is not merely a feature found in unrelated documentation.

A single reviewed controller can check a **previously curated** checkpoint,
exact repository/session identity, current source/binding hashes and complete
saved-record readback, then allow or explicitly deny compaction. Missing, stale,
oversized or failed readback must deny. Hook exceptions, empty output or an MCP
tool error are not substitutes for an explicit tested denial.

This deterministic review checks freshness and recorded fields. It does not
create an independent semantic review of the facts. A hook cannot ask the paused
model to curate a new handoff in that same turn. Save at meaningful milestones;
if the guard finds stale state, correct and verify it before retrying.

Matching handlers can run concurrently. Separate save, review and compact hooks
therefore do not establish transactional ordering. Use one controller and verify
its success **and failure** timing with the actual client before advertising an
automatic guarantee. Hook definitions also require host trust of their current
hash. Trust review is distinct from whether checkpoint writes are allowed.

## Why restoring the old definition would fail

The repository hook file currently has an empty `hooks` object. Its preserved
historical definition pins the old recovery binary and policy, while the current
Codex binding points to the canonical binary. The controller rejects that
mismatch. The prompt observer only hashes the owner event; it does not prepare a
fresh factual handoff. The prepared current-state/handoff files are absent.
The controller source itself still matches its old pin.

The existing `save_before_compaction.py` bridge also requires a parent transport
that supplies genuine host events, ordinary approved MCP calls and the same
thread's compaction RPC. It is not an autonomous compact command. Fabricating an
owner event or interpreting the native empty RPC acknowledgement as the bridge's
bound acceptance receipt would bypass its contract.

The next automatic-controller qualification belongs in the canonical planner:
prepare a current exact-target preview, review/trust it, and test successful save,
failed save, stale handoff, failed readback, manual and automatic compaction, and
same-thread completion. Until those pass, the explicit workflow above is usable;
the hook ordering guarantee remains unqualified.

## Evidence

The active VS Code extension is `26.1007.21434`; its running app-server is
`codex-cli 0.162.0-alpha.17.2`. The running executable hash matched the installed
binary. See the [local verdict and source locators](../.codex/recovery/20261012T-research-execution/hook-verdict.md)
and its version-matched generated schemas. Inspection did not activate hooks,
change host configuration, start a model turn or compact any conversation.
