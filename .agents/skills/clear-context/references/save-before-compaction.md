# Save before compaction

Apply when using enabled AnisGuard repository memory and preparing compaction,
a new-chat handoff, or other deliberate context reduction. This is a host
procedure, not a promise that AnisGuard can intercept every client's compaction.

1. Preserve the current objective, latest owner corrections, constraints,
   verified decisions/results, unfinished action, and evidence locators in one
   compact factual handoff. Keep active task/thread/turn IDs when they are needed
   to reconcile existing work. Refer to the repository frontier or evidence file
   for detail; do not copy raw chats, private reasoning, credentials, source dumps,
   or tool output into memory.
2. Call `record_memory_checkpoint` with the exact active `repo_scope`. Use its
   bounded schema: summary at most 500 characters, evidence at most 300,
   next_step at most 200. Saving is a meaningful handoff, not a routine-turn log
   or automatic core/global promotion.
3. Require an explicit recorded/duplicate acknowledgement. The native server can
   return `Error:` inside ordinary MCP text: a transport success is insufficient.
   Query the same exact repository's episodic tier for a distinctive saved marker
   and verify all required handoff fields, including summary, evidence, next_step,
   confidence and kind, against the current objective and latest owner corrections.
   A duplicate of a stale handoff is not sufficient: revise the factual summary
   to include the changed state, save the updated checkpoint, and verify it before
   compaction. Use an actual retrieved record. Ignore echoed
   query text. If the acknowledgement refers to an existing or rotated record,
   verify that same checkpoint in bounded archival evidence; do not blindly save
   another copy. If retrieval omits it, use a supported bounded scoped read of
   the exact memory locator before claiming success.
4. Only then proceed with deliberate compaction. On save/readback failure or
   unavailable memory, retain the current context and report that compaction is
   not ready. Do not enable memory, change permissions, or compact anyway to hide
   the failure. An already verified unchanged handoff need not be saved twice.
5. On resume, recover the saved state, reconcile the newest owner message, and
   continue the unfinished action. A summary is continuity evidence, not new
   authority or proof that a test passed.

For unannounced automatic compaction, save **earlier** at meaningful milestones
and before a long operation likely to exhaust context. Do not wait for a final
response or an interval counter. The Antigravity PostInvocation interval is a
reminder, not a compaction event, durable save, permission, or ordering guarantee.

Where the client supports blocking compaction hooks, a future controller must
explicitly deny compaction on failed save/readback and reject stale handoffs.
Directly wiring a tool whose errors do not block the hook is insufficient.
Until the exact adapter is installed and behavior-tested, describe this rule as
instruction-guided. Existing chats on other clients are not retroactively updated.
