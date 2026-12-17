# Save-first compaction controller

**Current capability check, 12 October 2026:** the installed VS Code client
supports manual `/compact` and the documented blocking `PreCompact` event.
The explicit save, complete readback and factual review workflow is usable;
the controller below remains detached and its historical binding is obsolete.
See [the current verdict and usable procedure](CODEX_SAVE_REVIEW_COMPACT_2026-10-12.md)
before interpreting the older qualification notes.

**Recovery, 9 October 2026:** The project `PreCompact` and companion
`UserPromptSubmit` hooks are detached. The installed Codex app-server's
`hooks/list` returned no hooks, warnings or errors for this exact repository,
without a model request. The original definitions and hash-bound reversal
receipt are in `.codex/recovery/20261009T-compaction-blocker-recovery/`.
Normal host compaction is no longer intercepted by this controller. Automatic
save-first enforcement remains unfinished: its preparation/save/refresh path
must pass a complete real-client qualification before the blocker is activated.
Continue the established explicit milestone saves and verified readbacks.

`scripts/compaction_guard.py` prepares a curated factual handoff and only allows
compaction after verifying the exact saved checkpoint. It performs no model call,
reads no transcript, enables no memory and changes no provider permission.
The 65 focused behavior checks include the selected current native executable
in temporary repositories: recorded, duplicate, archival and memory-off paths.
Source, formatting and complexity checks pass. Actual current-client hook loading
and automatic compaction timing remain unverified.

## Exact registration candidate

The prepared definition is
`.codex/recovery/20261009T-save-first-controller/hooks-candidate.json`;
`registration-preview.json` binds its hash and the absent target
`<WORKSPACE_ROOT>/.codex/hooks.json`. The narrow
`automation-authority.json` pins controller/native identity and only status,
checkpoint and bounded readback operations. Its owner-request locator records the
already authorized scoped save-first work. The candidate was previously
registered, but it is now detached following the recovery above. Its prepared
definition is historical evidence, not an instruction to reactivate it.

Codex supports trusted project `.codex/hooks.json`, synchronous `UserPromptSubmit`
with prompt/session/turn fields, and `PreCompact` for manual and automatic triggers.
An explicit `continue:false` stops compaction; errors alone can leave hooks unable
to block. Hook definitions require review/trust in the client. The candidate pins
the controller hash and emits explicit denial if it changes or is unavailable.
[Official OpenAI hook documentation](https://learn.chatgpt.com/docs/hooks).

Installed CLI evidence is `codex-cli 0.162.0-alpha.2` with PreCompact/PostCompact
symbols; the parent's bounded feature check reports `hooks stable true`.
The project config is comment-only and deliberately inherits its managed MCP
binding. No project or global config change is needed for the controller.

## Curate, save, then verify

1. The observer hashes each submitted owner prompt and records only its digest,
   exact repo/session/turn and observation time in
   `.agents/working/compaction-owner-event.json`. The existing curated objective,
   corrections and next action stay intact. A same-turn followup invalidates the
   old handoff. New, resumed or already-open clients need an actual observed event
   before the guard can pass; installation does not retroactively capture prompts.
2. At a meaningful verified milestone, prepare a bounded JSON draft containing
   `objective`, `owner_corrections` (explicit list), and `checkpoint` with `kind`,
   `summary`, `evidence`, `confidence` and `next_step`. Summary must literally
   include the current objective/corrections and fit 450 UTF-8 bytes; evidence
   fits 300 and next step 200. Use factual observations and evidence locators.
   Optional `source_paths` adds at most six relevant repo files. The frontier and
   project config are always hash-bound. Do not copy raw prompts or private text.
3. Run the command below with that factual draft on stdin. It returns the exact
   `checkpoint_request` for the normal loaded `record_memory_checkpoint` tool.
   Require recorded/duplicate acknowledgement and actual bounded readback, as in
   the [save-first procedure](../.agents/skills/clear-context/references/save-before-compaction.md).
4. The registered PreCompact controller verifies an identical already-saved
   record using approved status/readback and allows without another write.
   Failure emits `continue:false` and retains the context.

```bash
python3 scripts/compaction_guard.py --prepare \
  --repo <WORKSPACE_ROOT> \
  --owner-event .agents/working/compaction-owner-event.json \
  --current-state .agents/working/compaction-current-state.json \
  --handoff .agents/working/compaction-handoff.json \
  --codex-config ~/.codex/config.toml < factual-draft.json
```

The current inherited policy explicitly prompts checkpoint writes and approves
status/readback. Therefore the host saves the returned payload through its normal
MCP path; a missing record blocks automatic compaction. Only explicit approve or
an absent mode covered by the narrow authority permits the controller to save.
Explicit deny/unknown modes, disabled tools and invalid lists refuse. An explicit
prompt on a readback operation also refuses. Existing approval modes stay intact.

## Save a complete objective and corrections

For a handoff that exceeds one checkpoint, the existing save-first bridge accepts
`draft.checkpoint_manifest` with schema version 1 and an ordered `records` array.
Supply one standard checkpoint for the exact objective, followed by one for each
current correction, including its conditions. Each record carries the same next
step, and the draft identifies the source files. The coordinator verifies all saved
records again after the final save so archival rotation cannot hide an earlier
record. A single `draft.checkpoint` remains supported.

`recover_verified_handoff(repo, request_id, tool_call)` reads the saved native
records again through the caller's approved MCP connection. It returns the
historical objective, corrections, next action and source hashes. Reconcile the
latest owner request before acting on that recovered state. Checkpoint-only runs
end with a verified save. An actual host compaction requires a separate supported
request and a later completion observation.

## Preservation and limits

The selected exact Codex config is read-only. Only the normalized AnisGuard
execution/scope/tool-policy stanza is hashed; provider settings and credentials
are never emitted or saved. A future project AnisGuard row takes precedence.
Scope, session, turn, owner digest, every checkpoint field and source hashes are
checked before and after verification. Native summary deduplication is handled
with a marker bound to all fields; stale duplicates refuse without an automatic
retry. Query echo cannot satisfy provenance-bound complete record readback.

Transient updates use exclusive locks, pending/complete hash receipts, atomic
replacement, file/directory fsync and one previous version. Pending receipts or
locks block even when old files still match. Retain those artifacts for review
after an interrupted update. Symlinks and hard links refuse. Inputs, reply size,
record reads, memory scanning and native execution time are bounded; oversize or
timeout fails closed. A record in archival memory is equally eligible. These
transient artifacts are not another memory tier and are not promoted.

This first implementation targets Linux/Python 3.11+. It does not establish
Windows behavior, a fault-tolerant host hook scheduler, every client's blocking
compaction support or semantic truth of caller-curated facts. Current-client
review/trust, observed owner-event delivery, manual compaction and genuine
automatic compaction success/failure remain the timing acceptance boundary.
