# Cooperative coordinator contract, version 1

This is an opt-in board contract, not a finished three-application coordinator.
It separates session origin from the current coordinator. Neither identity is
authenticated: both are caller attestations. It grants no additional permission.

## Start and transfer

Use the existing `liaison_preview` / `liaison_apply` flow, or the Python board
API. A new `start_session` request may include `coordinator_contract: 1`.
The session starter becomes coordinator at generation 1. There is no fixed
application or model: Codex, Antigravity, or another compatible MCP client label can occupy the role.
Underlying model selection remains an adapter concern, not board authority.

In these sessions, `submit_task`, `renew_session`, `close_session` and
`transfer_coordinator` require the current coordinator's actor/client pair and
an exact `coordinator_generation`. The session's existing expiry bounds the
coordinator lifetime. Session origin stays unchanged after a transfer.

`transfer_coordinator` takes these additional fields:

- `coordinator_generation`: the current generation, not the proposed next one.
- `next_actor` and `next_client`: the explicitly selected next participant.
- `handoff_summary`: bounded structured task/evidence summary, not credentials
  or private reasoning. The existing session goal, tasks, evidence and pending
  claims remain in the same board.

Transfer uses an exact preview acknowledgement, existing atomic write/lock and
recovery receipt. It increments the generation. Competing or stale previews
fail rather than overwrite a newer board. Existing receipt reversal remains an
explicit recovery operation and restores the previous board, including its
coordinator; it is not a monotonic external dispatch fence.

Old coordinator labels and old generations cannot submit new tasks or control
the session through this contract. Existing task claims, results, evidence and
review operations remain unchanged, allowing in-flight workers to finish.
Participant capability qualification and authenticated handoff acceptance are
not implemented. Selecting a label does not prove that application is connected.

## Compatibility and limits

Sessions created without the opt-in retain their original semantics and do not
silently gain new restrictions. They cannot transfer coordinators. New readers
accept legacy state; older executables may reject opted-in state and must not
be used against it. No existing on-disk board is migrated automatically.

The generation check does not intercept shell writes, authenticate clients,
grant model/tool permissions, initiate a provider call, or change host approvals.
Peer Workstation still needs its durable background-job interface. There is no automatic
role election, model switch, task acceptance or memory promotion.

## Codex dispatch admission

The Codex adapter includes the current coordinator's version, actor, client and
generation in newly prepared envelopes for opted-in sessions. The host refuses
an envelope missing that binding or carrying a stale one. Legacy sessions and
their envelopes remain unchanged.

Immediately before committing its durable send reservation, the host holds the
same board transaction lock used by coordinator transfers and rechecks the
binding. A transfer that wins this ordering prevents the old prepared job from
being admitted. A job whose reservation was already committed remains in flight
and can finish after a transfer. The lock is released before the provider turn
request; it does not remain held while the provider works or waits for approval.
This orders local admission, not the provider's eventual receipt of bytes.
An abrupt process death while holding the existing board lock can leave its
marker behind. Later admissions then fail closed pending explicit lock recovery;
they never delete an unknown marker or treat a timeout as permission to retry.

Original jobs retain their identities and recovery rules. Inspect, cancellation,
reconciliation and result review do not require the old coordinator still to
lead, although their existing task/source/claim checks continue to apply. Board
receipt reversal remains explicit recovery, not a globally monotonic fence.

This Codex boundary has inert transport tests, not fresh live-provider proof.
No Peer Workstation execution adapter is implied by this route.

## Antigravity dispatch admission

New opted-in Antigravity packets bind coordinator identity/generation separately
from task identity. Admission holds the same board lock while validating the
packet and committing the one-shot provider reservation. Missing or stale
bindings fail before admission. Already-admitted jobs retain their original
identity and may finish and be reviewed after a coordinator-only transfer.

Post-admission validation reads committed board snapshots and checks relevant
task, claim, session and source state across those reads. A concurrent transfer's
lock marker alone is not revocation of admitted work. Coordinator-only changes
are excluded; source/claim drift and closed sessions still refuse. The legacy
non-opted-in route keeps its original semantics.

These are inert transport proofs. No real provider was called or live board
migrated. Experimental opted-in packets from before this adapter change are not
qualified: their fingerprint included coordinator state differently. Preserve
any such journal/results for inspection; do not retry a reserved job or silently
rewrite its binding. Ordinary legacy packets without coordinator state are
covered by regression tests.

CPU-only coverage is in `tests/test_liaison_coordinator.py` and
`tests/test_liaison_dispatch_coordinator.py`, alongside existing board and host
tests, plus `tests/test_liaison_antigravity_coordinator.py`. Full cross-application
qualification remains open.
