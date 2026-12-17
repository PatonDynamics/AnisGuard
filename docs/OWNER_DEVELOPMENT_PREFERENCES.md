# Owner development preferences

Recorded from the owner's explicit requests on 9 October 2026. These preferences
guide implementation choices; they do not authorize replacing existing modules,
changing provider accounts, or modifying another repository's configuration.

## Speed and language choices

The owner uses an older machine and wants a responsive application, quick startup,
low idle overhead, fast runtime operations **and** fast development/test loops.
Prefer Rust, C++, or appropriate WASM for new performance-sensitive components.
Assembly is acceptable for a demonstrated bottleneck when its maintenance and
portability costs are justified. WASM is an execution target, not an automatic
speed improvement.

Preserve functioning Python orchestration and reference/test code. Measure the
actual slow path before selecting a language or moving a module. First reduce
repeated scans/parsing, unnecessary I/O, process startups, excessive allocations,
and unbounded loops. Choose the smallest change that improves the measured path
without losing behavior, permissions, recoverability, or iteration speed.

## Context and callable capabilities

Keep a compact catalogue of available tools and skills. Retrieve relevant
definitions, skill bodies, and references only when needed. A catalogue entry
must show whether the current client can actually call or load the capability.
Do not confuse calling a tool with the host sending its definition to the model.

Preserve the complete original doctrine and accumulated capabilities. Disabling
whole plugins is not the preferred response to excessive context. Verify the
client's supported discovery and invocation path before claiming reduced context
or restored callability. Local byte counts are not provider billing.

## Retrieval work: backend outcome first

Recorded from the owner's 22 October clarification. The primary deliverable is
real backend retrieval dynamics: what is captured and indexed, eligibility and
ranking, dependency and historical-use evidence, source freshness, compression,
latency, scoped delivery, feedback and recall. A viewer helps inspect those
behaviours; it does not replace their implementation or prove them working.
Keep source implementation, integrated consumers, actual runtime delivery and
owner acceptance distinct. After the current theme correction, audit the whole
22 October workday for placeholders, invented data, incomplete wiring and
unsupported completion claims, using dated receipts and actual-path evidence.

## Completion and evidence

Recorded from the owner's explicit request and clarification on 21 October 2026.

The Zeno's-paradox instruction concerns unfinished delivery: an agent must not
complete three quarters of an agreed task and treat that as the whole result.
Breaking work into steps is useful when those steps lead to a finished outcome.
Do not substitute partial wiring, placeholders, simulations, demonstrations or
passing component tests for the actual promised behaviour.

Before substantial implementation, state the complete user-visible outcome and
its acceptance criteria in the existing canonical task or tranche. Include the
real entry point, consumer and result, relevant failure behaviour and protected
existing capability. Keep that parent commitment visible while doing finer work;
do not silently narrow it, add new prerequisites or rename the remaining part
as an optional later task.

At a completion junction, check every agreed criterion against concrete evidence
from its actual execution path. Review the implementation for missing consumers,
stubs, fake success, unwired controls and untested boundaries. Code written and
tests passed support evidence; neither establishes delivery by itself. Use the
actual host, rendered interface or target platform when that is part of the
promised result, and obtain independent review when the risk warrants it.

Mark a task complete only when all required criteria are met. If one remains,
keep the parent task open, name exactly what is unfinished, record the failure
or missing evidence, and continue the authorised work. Do not describe a 75%
implementation as finished. A separate genuinely later owner/platform gate may
remain open only when it was already outside the current task's acceptance.

Work through one major step at a time against the full parent outcome. For each
step, implement, run its required checks, review, finalize, and log the actual
result, a concise summary, and any open acceptance before advancing. Independent
coders may work on separate paths within that step; the conductor integrates and
reviews their work before closing it.

At meaningful milestones, reconcile `capability_ledger.json`, its generated Work
Plan, the working frontier and a saved/read-back AnisGuard checkpoint. Record
actual changed paths, achieved behaviour, checks and remaining criteria. Preserve
receipts as dated evidence and distinguish implemented, integrated and qualified.
Do not repeat settled research or gates without changed inputs or a new failure.

Use parallel Luna coders on independent, explicitly owned paths when supported
by the current host. Give compact scoped briefs once, keep workers and conductor
implementing in tandem, and review/integrate at meaningful milestones. Preserve
model choice, permissions and recovery requirements. Coordination, polling,
tranche numbers, test counts and code volume do not replace finished behaviour.

## Plain-English explanations

In chat and Markdown, explain technical subjects from first principles: say what
an idea does and why it matters before relying on its name, then explain any
necessary terms in familiar language. Do not assume the owner knows jargon or
talk down. Keep the technical depth needed to evaluate the result and its
uncertainty. Distinguish what was observed, what is inferred, and what remains
unproven. Use a practical example or clear timing breakdown when it helps.

## Continuity and coordination

When AnisGuard memory is enabled for the current repository, save a compact,
evidenced handoff and verify the saved record **before** deliberate compaction.
For clients without a blocking compaction hook, save earlier at meaningful
milestones. Never present a summary reminder as a completed memory save.

The owner wants a central liaison station showing participating clients, agents,
public dialogue, direction, evidence, and review. Codex is the preferred
coordinator. Keep repositories' memories and clients' permissions separate.
Use compact agent briefs, bounded delegation, explicit model/quality choices,
and visible recovery rather than reciprocal loops or hidden provider fallback.

For visual work, apply [the interface preferences](OWNER_DESIGN_PREFERENCES.md):
polished modular glass, readable opaque surfaces, practical language, or a
deliberate coherent circa-1997 alternative.
