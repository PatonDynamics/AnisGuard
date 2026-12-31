---
name: anisguard-recovery-safety
description: Designs and reviews preservation-first AnisGuard mutations with preview, ownership proof, hash-bound receipts, atomic apply, drift refusal, recoverable reverse, and non-destructive panic behavior. Use for deploy, repair, undo, reset, cleanup, migration, upgrade, settings, hooks, instructions, plugins, or memory changes.
---

# AnisGuard Recovery Safety

Assume any existing repository or home-directory artifact contains user-owned
state. Filename, location, marker text, or stale memory is not deletion proof.

## Classify the operation

- `inspect`: read-only inventory;
- `merge`: add or replace one uniquely owned block or structured key;
- `detach`: disable a managed runtime binding or task;
- `reverse`: restore a receipt-bound prior value;
- `archive`: preserve displaced bytes for manual recovery;
- `purge`: exceptional deletion requiring explicit owner authorization covering
  the exact targets, distinct from authorization to repair or deactivate.

An existing explicit approval or standing retention policy remains valid within
its exact scope; do not ask again merely because this skill was loaded. Neither
age, a filename nor a successful repair implies deletion permission.

Never disguise `purge` as reset, repair, migration, or deactivation.

## Required mutation protocol

1. Resolve and display exact targets.
2. Capture type, size, pre-hash, ownership evidence, and existing mixed content.
3. Preview the precise block or keys to change and the expected post-state.
4. Write a pending receipt before mutation.
5. Apply through a staging file and atomic replace.
6. Verify the post-hash and finalize the receipt.
7. On failure, preserve evidence and report the actual state. Cancel only when
   no mutation occurred. After any write, retain the pending/partial recovery
   state until verified recovery; a failed command is not proof of rollback.
8. Reverse only when the live hash matches the receipt's post-hash.
9. Preserve displaced current bytes before restoring old bytes.
10. Retain receipt and recovery material after reversal.

Missing, legacy, inconsistent, or drifted receipts fail closed.

## Containers and mixed files

- Never recursively remove user-owned `.agents`, `.codex`, `.github`, `.gemini`,
  memory, skills, agents, rules, hooks, plugins, backup containers or user config
  as a repair, reset or cleanup shortcut.
- An exact owned backup or version may be retired under an explicitly approved
  retention/upgrade policy only after fresh identity/hash checks and proof that
  the required backup and immediate rollback remain. This does not authorize
  removal of a mixed user container or unlisted material.
- Never replace an ignore or instruction file wholesale when a managed block
  suffices.
- Reapply must replace the same marker block, not append duplicates.
- Structured config must preserve unknown keys and refuse invalid input.
- Global changes require a separate preview from repository changes.

## Panic and undo

Panic is emergency deactivation: stop AnisGuard tasks/watchers, detach managed
MCP entries, and neutralize active managed blocks where ownership is proven. It
does not restore every historical setting and never deletes user containers.

Undo is receipt-led restoration of one known operation. The UI must not describe
panic as complete restoration. Offer `Preview deactivation`, `Deactivate`, and
`Undo last verified change` as distinct actions.

## Acceptance matrix

Test absent, pristine managed, mixed user/managed, invalid structured, symlink,
read-only, drifted-after-apply, interrupted-write, repeated-apply, repeated-
reverse, upgrade, repair, and panic cases on Linux and Windows.
