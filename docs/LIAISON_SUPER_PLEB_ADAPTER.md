# Super Pleb station adapter: current qualification

13 November 2026. Explicit opt-in launch is implemented in source. One owner-approved
fictional live DeepSeek test has now passed; installed apps are unchanged.
An unbound adapter still refuses to launch. Do not confuse source capability,
synthetic qualification, real credential approval and owner acceptance.

## What exists

- `liaison_superpleb.py`: supplied-evidence adapter recognized by the station.
  Preparation accepts an optional explicit `launch_binding`. It freezes that binding
  into the preview, verifies it at admission and invokes the selected local peer.
- `liaison_peer_launch.py`: versioned explicit launch binding. It requires the
  Electron executable, complete peer ASAR and selected settings file with SHA-256
  hashes; separate private journal/runtime directories; an optional hash-bound Xvfb
  wrapper; explicit desktop-session inheritance choice; and the exact execution
  acknowledgement. No profile, executable or credential is discovered automatically.
- `liaison_peer_process.py`: Linux-only bounded sequential stdio transport, no
  retries. Chromium diagnostics are accepted only under a narrow pattern and an
  8 KiB cumulative cap; other non-JSON output fails closed. EOF gets bounded grace,
  then owned-group cleanup stops remaining descendants before reaping the leader.
- Super Pleb's `build-liaison-peer.cjs`: explicit new-output-only standalone ASAR
  builder. It does not install or replace the ordinary app. Its dedicated
  `liaison-peer-entry.ts` calls the common headless boot function directly.

Electron's `require.main` points to its bootstrap, not the app entry. A production
ASAR startup test exposed this; a dedicated entry fixed the confirmed defect.
Earlier fake-entry tests did not establish production-entry startup.

## Authority, source and recovery invariants

A live `superpleb` task claim and explicit coordinator contract are required.
Claimed UTF-8 evidence is path/hash bounded, sensitive-marker checked and supplied
without tools. Prepared task, evidence, selected model, budgets, launch binding and
coordinator snapshot are acknowledged together. The shared board lock fences the
local durable reservation; locks release before peer communication. Leadership
transfer preserves admitted jobs but does not relax relevant task/source checks.
Caller identities remain attestations, not authentication or permission grants.

Canonical task and job identities prevent duplicate dispatch. Recovery sends only
`get`; cancellation only `cancel`. Neither reaccepts or reruns an uncertain job.
A cancellation after send is not claimed successful without peer evidence. Completed
results can win a cancellation race and cannot be replaced by reordered replies.
Reported model identity remains separate from requested model and is not attestation.
All results require caller review and current relevant source/board authority.

Bound execution passes the expected settings SHA to the child, which checks the
exact bytes it parses before decryption. This closes the prelaunch-hash/later-read
race. Only the selected encrypted API key is decrypted by the isolated accessor.
No unrelated credential migration or settings writes occur.

Recovery starts execution-disabled, with an unused placeholder profile; the original
settings file need not exist. Authorized DISPLAY/XAUTHORITY inheritance is retained
for desktop-display recovery, while DBus credential-session inheritance is omitted.
A settings or runtime/profile change never silently selects another provider.

Hashes are cooperative drift checks, not signatures. The Electron binary is checked,
not every system/shared-library dependency. Runtime and bundle paths are verified
before spawn, not held immutable against a hostile same-user writer throughout
execution. The state directories and selected software are trusted. This is not an
authentication layer or sandbox against another process with the same user's access.

## Verified evidence

- 13 focused inert adapter tests cover station arm/wake/dispatch/review, refusal,
  transfer, cancellation, duplicate prevention, uncertain recovery and stale replies.
- An earlier broader station/Antigravity/initial-peer run passed 76 tests.
- Current combined launcher/transport/adapter suite: 29 tests passed. It includes
  actual Electron 43.3.0 source and disposable ASAR fixtures, bound-ASAR execution
  without replacing `_connect`, separate-process recovery after removing the synthetic
  settings file, settings/runtime drift, private paths and display-env recovery.
- The production standalone ASAR boots with execution disabled and a nonexistent
  settings file; its builder refuses to overwrite an existing output.
- Super Pleb's current offline suite: 29 tests passed, including settings-byte drift
  rejected before decryption or transport invocation.

Actual enabled execution tests used synthetic settings, a fake decoder and an
in-memory fake provider only. No real keyring or provider was used. The existing
`release/linux-unpacked/resources/app.asar` was inspected read-only: no peer modules,
main `dist/main/index.js`. It was not launched, rebuilt or replaced. Standalone test
packages do not establish the installed release's behavior.

Receipts: `.codex/recovery/20261113-superpleb-adapter/LAUNCH_RESULT.json` plus the
prior adapter/transport receipts. Old receipt hashes describe their exact earlier
tranches, not the current changed files.

## Remaining real-use gate

Before creating a non-test binding, obtain the selected profile/runtime/package,
provider/model, bounded task and input disclosure scope, budget and keyring/session
permission. Then qualify real secure-storage identity, a narrowly authorized live
provider run, foreground coexistence and all three real client transfer directions.
A literal acknowledgement inside a caller-created packet is not evidence the owner
authorized those actions. No standing approval was created. A scoped qualification binding was created only
for the authorized fictional test described below.
T716, Super Pleb CODEX-003 and the complete three-app outcome remain in progress.


## First authorized live qualification

The owner authorized fictional DeepSeek tests under A$1 total. One actual completion
was dispatched using the configured DeepSeek V4 Pro account, with no project contents
sent. The exercise asked for a short clamp function and three assertions. The returned
code passed all three supplied assertions plus eight independent boundary cases under
restricted AST validation. A separate execution-disabled process retrieved the same
durable result; no provider retry was made. The original settings bytes were unchanged.

Compatibility issues found before the paid request were fixed without changing the
user's profile or keyring: the isolated peer needed the existing `desktop` storage
identity and the explicitly inherited desktop selectors to use `gnome_libsecret`
rather than insecure `basic_text`. Only the selected API key was decrypted. Existing
source settings may be group-writable because the child checks the exact frozen SHA
before decryption; executable/bundle permissions remain restrictive. No original
file permissions or saved credentials were changed.

The lane now explicitly disables thinking and preserves bounded validated token usage
in the peer journal. The adapter's reviewed result does not retain token usage, so
accounting uses the validated peer record. New offline tests verify the envelope,
usage round-trip, invalid usage rejection and storage-identity allowlist.

Provider evidence: reported model `deepseek-v4-pro`; 266 input tokens, 50 output,
no cache-hit tokens. At the official published peak rates (US$1.32/M uncached input,
US$3.96/M output), usage-priced cost is US$0.00054912. The 12 November RBA reference
of US$0.6841 per A$1 gives approximately A$0.000803. This is a calculation from
verified provider usage, not a verified invoice/account debit.

Before dispatch, the official offline tokenizer counted 262 input tokens; an 8192
billed-input ceiling and 512-token output cap were budgeted at a conservative
A$3/US$1. The computed upper estimate was A$0.03852288; A$0.05 was durably reserved.
A four-attempt planning sublimit would reserve A$0.20, below the owner's cap; the
executed harness actually permits only its single unique dispatch and refuses reuse.
Only one paid call was used; its reservation remains retained, with no further paid
call planned. An initial local setup-helper failure occurred before any provider
reservation/call and was corrected; uncertain paid requests were never retried.

Sources: https://api-docs.deepseek.com/quick_start/pricing/ and
https://www.rba.gov.au/statistics/frequency/exchange-rates.html .
Receipt: `.codex/recovery/20261113-superpleb-adapter/live-qualification/summary.json`
and `budget.json`. Independent read-only review confirmed arithmetic and recorded
completion. Current offline checks: Super Pleb32 tests; focused Python18 tests.

Foreground coexistence remains unproved because no foreground Super Pleb process
was observed. No live Codex or Antigravity dispatch occurred. One small coding task
and get-only recovery do not establish the entire three-app coordination outcome.
