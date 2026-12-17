# Liaison, approvals and retrieval: bounded review

Reviewed 18 October 2026 against source, current native MCP and primary upstream
documentation. The owner's current request selects this study before resuming
standing work, then explicitly authorizes an optional Antigravity CLI install.
No model task was started during this review. Existing frontend, native-build and
six-project evidence was reused. No peer repository was changed.

## Recommendation

Extend the existing liaison board and execution journal with a supported,
event-driven worker connection. Use deterministic code for task ownership,
dispatch limits, status and already-authorized action checks. Wake a model for a
bounded task, an unresolved choice or a final independent review. Keep Codex as
the preferred lead, with Antigravity and Super Pleb as separately qualified
workers. Do not place another general agent framework over all three by default.

The installed CLI and its optional checks are a first concrete integration step,
not a claim of authenticated worker dispatch or automatic approvals. The next
worker must retain the existing task/source/claim bindings and reservation before
dispatch. A lost response requires reconciliation of the original task, never
an automatic replacement run.

## What is verified now

Native MCP is bound to this exact repository, implementation `native_cpp`, version
1.11.2, memory healthy and HeLa process mode `learn`. The prior completed Argon
task and this study checkpoint were retrieved from actual episodic records.

The owner reported Codex remaining allowance 86→77 and Argon 100→71: decreases of
9 and 29 **percentage points**. These are baseline observations, not equivalent
token, money or efficiency measurements. Workload boundaries, quota denominators,
reset times and background activity were not instrumented. The earlier Argon
workflow took about 57 minutes, including its tool/approval work; this is not a
clean model-speed benchmark. Evidence: the recovery study's
`USAGE_OBSERVATION.json`, and the prior dispatch/completion receipts.

The helper's JSONCrack report claimed an inspected Apache-2.0 donor with 121 files
and 610 nodes, coupled to a named frontend stack. Its cited
`PEER_SOURCE_LENS_RESULTS.json` is a 4,722-byte list with no JSONCrack entry or
string. Thus the citation proves none of those assertions or the suitability
conclusion. That is unsupported provenance, not a finding against JSONCrack.
The separate assertion that a build pipeline was disallowed also conflicts with
the owner's explicit contained-bundle authorization. Both corrections remain
preserved in the prior handoff; finished explorer reuse remains open.

## Approval layers and the hook correction

These are distinct layers: owner authority; AnisGuard review rules; the client
permission preset and explicit rules; OS sandbox access; app/tool authentication.
One layer allowing an action does not answer a request from another layer.
Google documents explicit rule precedence above its permission presets.
[Antigravity permissions](https://antigravity.google/docs/permissions/).

This repository's `.agents/hooks.json` enables `anisguard-owner-control-v1`.
Its `PreToolUse` handler deliberately emits `force_ask` for commands, writes and
delegated/persistent actions even when permission was cached. Its separate
`PostInvocation` handler emits a save/checkpoint reminder. The actual preceding
run's individual prompts have not all been causally attributed to this hook;
configured source is not proof of each live decision. No hook was removed or
weakened during this review.

The owner's recollection of the failed Codex save/review/compact work is supported
by `docs/ANISGUARD_COMPACTION_GUARD.md` and
`docs/CODEX_SAVE_REVIEW_COMPACT_2026-10-12.md`: that controller was detached and
complete client timing acceptance remained unqualified. A paused model cannot
compose a fresh handoff in its own blocking pre-compaction callback. The explicit
checkpoint-save/readback procedure is usable; automatic enforcement is not
established. This does not establish the original authorization/history of the
separate Antigravity review guard. Historical owner intent still requires a
precise reconciliation before changing that boundary. Do not reactivate the old
Codex controller as an approval-automation fix.

## Supported reuse candidates

| Candidate | Verified useful mechanism | Fit and limit |
| --- | --- | --- |
| Existing Codex App Server | Server-initiated approval requests have thread/turn/item identities, with decisions and resolved notifications. Usage events are separate. | Extend the existing AnisGuard adapter rather than create another Codex controller. Current `liaison_host.py` preserves an approval request but cannot forward its answer. Official protocol support does not prove our adapter implements it. [OpenAI documentation](https://learn.chatgpt.com/docs/app-server#approvals). |
| Antigravity CLI | Documented prompt/result streaming and usage fields; official subscription integration. | Best first candidate for the requested existing allowance. Headless input rejects approval-control messages; soft-denied tools can coexist with exit zero. Authentication, model availability and desktop-session interchange remain untested here. [Headless contract](https://antigravity.google/docs/cli/headless/), [credits](https://antigravity.google/docs/cli/credits/). |
| Antigravity Python SDK | `ask_user` callback and tool policies are explicit extension points. | Best documented Google approval callback, but it is its own harness. Its quickstart uses Gemini API credentials; this is not evidence that it spends the desktop subscription or offers its exact model choices. [Policies](https://antigravity.google/docs/sdk/policies/), [SDK](https://antigravity.google/docs/sdk/overview/). |
| ACP and codex-acp | Typed client/agent permission exchange and cancellation. | Useful common shape for future multi-client adapters; not a universal endpoint for existing desktop sessions. The inspected adapter is TypeScript, not a Rust binary. It adds another runtime if adopted; use direct App Server for the already working Codex lane. [ACP permissions](https://agentclientprotocol.com/protocol/v1/tool-calls#requesting-permission), [adapter](https://github.com/agentclientprotocol/codex-acp). |
| Claude Agent SDK | Runtime `canUseTool` callback can forward unresolved requests to a host. | Another example of supported approval brokerage; it does not approve Antigravity's requests or grant Anthropic entitlement through Google. No account or SDK was installed. [Approval callback](https://code.claude.com/docs/en/agent-sdk/user-input). |
| LangGraph | Durable interruption/resumption with explicit handling of repeated side effects. | Borrow the workflow principle if needed. Do not add another graph runtime or database just to duplicate the current journal. A resumed node can rerun earlier effects. [Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts). |

The primary Google SDK repository is not archived; inspected pin
`91dc5f84565bb505577ac9524f107f453a6e8d1f` (Apache-2.0).
The ACP adapter is not archived; pin
`59974c7d173e4fd6ef9498fc1e91779606c2404d`; its actual licence text is Apache-2.0
although GitHub metadata says NOASSERTION. No framework source was copied into
the product. Small pinned source capsules, original licence files and per-file
hashes remain in the recovery study, with the download receipt.

Source Lens examined those selected source capsules and the Von capsule as data.
All three runs succeeded, `runtimeVerified=false`, `coverage=partial`.
SDK: four Python sources; ACP: four TypeScript sources parsed, three returned,
one source and 460 discovered facts omitted by the bounded output; Von: four
Python sources. These results are navigation evidence, not whole-repository
qualification or runtime tests. Relevant permission code was also read directly.

## Jev and a CPU-only decision layer

The identified Jev is **TypeSafe AI's** structured decision model, not an
Anthropic product. It can choose among supplied actions rather than write a
general answer. It therefore fits between an authorized task and worker
selection, or as a retrieval-relevance adviser, not as a replacement for memory,
the coding model or authorization.
[TypeSafe's introduction](https://typesafe.ai/blog/introducing-system-one-models-and-jev).

Von is an Apache-2.0, 395M-parameter alternative with an OpenVINO CPU path. The
actual repository and README now mark it **archived/concluded on 17 October**,
so it is a research reference rather than a recommended maintained dependency.
Inspected pin `a47a74efb34ef7239e6df4705bbdfea42c63197a`; model card describes
1.5 GB fp32 weights. GPU headline timings do not establish speed on this older
machine. No weights or inference framework were downloaded.
[Pinned source](https://github.com/wfzyx/von/tree/a47a74efb34ef7239e6df4705bbdfea42c63197a).

The MIT `open-system-one` benchmark includes CPU-only smaller approaches, but
its limited routing/classification experiment is not a coding-agent evaluation.
Use it as an experiment template, not proof of equivalence. Pin
`3543ef3b350cf930e1a779eb141117b07c09a07c`.
[Primary benchmark](https://github.com/alex-shekhter/open-system-one).

Prefer a deterministic router first: capability, explicit model selection,
current entitlement evidence, task dependencies, path ownership and bounded
concurrency. If routing still needs a model, trial it in shadow mode on reviewed
held-out tasks, record mistakes and abstentions, then compare total outcome and
cost with the deterministic baseline. Model confidence must never grant write,
network or spending authority. A compiled driver can reduce local overhead; it
does not make a learned model correct or remove remote generation latency.

## AnisGuard against the supplied RAG picture

The picture is a conventional embedding-based RAG pipeline. The important
function is relevant evidence reaching the model. A vector database is one
implementation, not the missing finish line by itself. BM25 is useful for exact
paths, task IDs and technical names; semantic retrieval should be added only for
a demonstrated paraphrase/recall gap. Anthropic's own retrieval work combines
lexical and semantic retrieval and evaluates their contributions.
[Contextual retrieval](https://www.anthropic.com/engineering/contextual-retrieval).

| Picture's function | Current real execution path | Remaining question |
| --- | --- | --- |
| Sources and extraction | Exact-workspace Codex/Antigravity conversation discovery and approved section sampling; separate repository source and curated memory. | Selection skips sources under budgets; discovery is not exhaustive capture. Super Pleb's private store is not automatically part of this reader. |
| Chunking and storage | Native source chunks/declaration anchors and three repository memory tiers; separate three global tiers for reviewed system/workflow facts. Conversation catalogue stores offsets/metadata rather than copying whole chats into memory. | Preserve corrections and original locators across every later summary. |
| Query and retrieval | `begin_session` calls the Python conversation sampler; `query_memory` independently runs C++ BM25 with optional HeLa association. | The host must invoke and use both paths appropriately. HeLa is generated association state, not a neural brain or another durable tier. |
| Relevant context | Bounded packing, scope/temporal provenance, omission notices and explicit evidence allowance. | Byte caps are not relevance guarantees. Large wrappers and repeated historical records can still waste context. |
| Generation and actions | The external coding client reasons over returned evidence. Liaison task claims and the Codex execution adapter form a separate action lane. | The board currently does not wake arbitrary clients; model prose is not action completion. |
| Feedback | Independent result review, factual checkpoint save and actual scoped readback; reviewed consolidation. | Continuous useful answer use, general cross-app execution and automatic save/compact remain unproven. |

Three concrete observations distinguish this audit from a generic architecture
proposal. This session's bootstrap returned a 15,460-byte packet with five
sections, including the latest owner request even though the caller supplied a
paraphrase of it. The current echo exclusion compares normalized text, so this
does not establish identity-aware current-turn exclusion. Catalogue receipt
reported 19,448,044 logical source bytes read, including 11,051,527 metadata bytes;
118,671,668 was selected source-file size accounting, **not actual physical disk
I/O or provider tokens**. Finally, one source query was refused as an ambiguous
filename rather than returning evidence. Better query binding, identity-aware
echo exclusion and progressive detail disclosure are more concrete next checks
than replacing BM25 on the strength of a diagram. No retrieval ranking was
changed during this review.

## Three clients without paying for three full supervisors

Super Pleb's bounded read-only source inspection found a model-independent task
scheduler, role/path boundaries, durable effect claims and host-owned tool-call
authority. Its current host still owns provider calls and workspace execution.
These are useful adapter patterns; no supported external AnisGuard dispatch
endpoint or live three-client task was demonstrated. Never copy its private
language-server transport or accounts as if they were a supported API.

The desired sequence is: owner objective → scoped task/evidence packet → one
claimed worker → supported client permission path → execution events → bounded
result and independent review → checkpoint/readback. Run independent tasks in
parallel only when their write paths and dependencies do not conflict. Limit
active work to the machine's measured capacity; three subscriptions do not imply
three independent runtime models or free extra compute.

A non-model event bridge can sleep until a result/approval/failure arrives. It
need not ask Codex to read every progress update. Send one compact brief and
evidence references rather than the coordinator's whole conversation. Continue
the same worker turn when supported. A final reviewer may still consume its own
allowance; rework, duplicated retrieval and routing calls count too. Spreading
account usage is load distribution, not a proven token reduction.

Before claiming savings, use comparable bounded tasks and record start/end
allowance timestamps, account window/model, coordinator and worker token counters
where actually supplied, cache/reasoning fields, tool/model call counts, waiting
time, latency, local RSS/CPU and accepted outcome/rework. Compare serial direct
work, deterministic delegation and optional small-model routing with the same
acceptance rubric. No paid benchmark was run here.

## Next implementation boundary

1. Qualify CLI authentication and the exact supported model/allowance without
   importing credentials or silently accepting extra-credit billing. Use one
   explicitly selected task only after its execution/approval contract is clear.
2. Extend the existing liaison journal with one supported adapter and public
   event projection. Add request-bound approval responses only where the client
   supports them; bind repository, task, thread/turn/item, exact action arguments,
   policy revision, expiry and single-use decision. Unknown requests remain
   pending. Test duplicate, stale, cancellation and crash recovery inertly first.
3. Reconcile the historical review guard with the owner before replacing its
   forced prompts with narrowly pre-authorized receipts. Keep save reminders and
   Codex compaction acceptance separate.
4. Run the existing natural owner-task continuity pilot before adding semantic
   retrieval or a decision model. Preserve the prior held-out failures and do not
   repeat sealed broad suites to manufacture a comparison.

T712 finished-tool reuse and owner visual acceptance, T707 daily workflow,
T708 usefulness, platform/family/public/Git gates remain open. This study and the
optional CLI checks do not close them. Source-level feature contract and actual
validation are recorded in the recovery study's final result.
