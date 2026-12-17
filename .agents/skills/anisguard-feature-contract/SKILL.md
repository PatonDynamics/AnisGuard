---
name: anisguard-feature-contract
description: Audits or changes an AnisGuard feature across UI, Python backend, Windows fallback, deployers, recovery, help, tests, and packaging. Use for feature work, toggle wiring, parity defects, misleading status, help updates, or claims that a module is missing, complete, or safe to remove.
---

# AnisGuard Feature Contract

## Law 0 — No Fakes, No Placeholders, No Semantic Spin

- If you claim a change is done, it must exist as real, wired, tested code on disk — never a stub, dead button, fabricated metric, or clever rewording that hides missing behavior.
- Keep mock/fixture proof strictly separate from live runtime and owner acceptance.

## Ponytail 7-Rung Decision Ladder (`DietrichGebert/ponytail`)

Before adding new code or abstractions, stop at the earliest rung that genuinely solves the task: (1) skip if unneeded (YAGNI), (2) reuse existing repo code, (3) use stdlib, (4) use native platform/UI primitives, (5) use an installed dependency, (6) keep it minimal and readable, (7) write only the smallest real, tested implementation. **Never** skip security, trust boundaries, `O_NOFOLLOW`/recovery safety, or accessibility.

Trace one feature end to end. Do not infer completion from a control, config key,
file, or passing unit test in isolation.

## Build the evidence row

Record:

- stable feature ID and user purpose;
- editable option, locked invariant, observed status, or unavailable roadmap;
- default, scope, supported clients, and supported platforms;
- frontend control and saved-config key;
- Python and PowerShell route/consumer;
- Bash and PowerShell deploy/remove behavior;
- files, settings keys, processes, and tasks touched;
- preview, receipt, reverse, panic, repair, and upgrade behavior;
- help entry and status evidence;
- focused, parity, package, and live-client tests.

Mark every field `verified`, `partial`, `unavailable`, `contradictory`, or
`unknown`. Include file and line evidence for non-obvious claims.

## Audit sequence

1. Start at the UI control and the request payload.
2. Follow the route into the actual consumer on both platform backends.
3. Follow every generated flag into both deployers and removers.
4. Inspect status detection separately from apply behavior.
5. Inspect undo, panic, repair, reapply, and upgrade behavior.
6. Confirm packaging includes the changed source.
7. Run the narrowest test for each affected layer.
8. Require a fresh client session before claiming client acceptance.

## Decisions

- If an editable control has no consumer, wire it or mark it unavailable. Do not
  leave a placebo.
- If behavior is mandatory, present observed health rather than a checkbox.
- If platforms differ, show the unavailable state; do not fake parity.
- Preserve a feature with uncertain provenance until current callers, package
  inclusion, tests, and purpose are accounted for.
- Update help from verified behavior, never the other way around.

## Status language

Keep these states separate: configured, written, disk-verified, package-verified,
process-running, protocol-responsive, client-loaded, and behavior-accepted.

Do not claim provider billing savings from local byte reduction. Report local
packet size, estimated tokens, and provider-reported usage as different metrics.

## Completion

Finish with the evidence row, tests run, remaining boundary, and whether help and
package state match. Do not call the feature complete while a supported platform
or advertised path remains unattached.
