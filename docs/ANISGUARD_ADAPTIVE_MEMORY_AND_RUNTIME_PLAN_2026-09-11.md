# AnisGuard adaptive memory and runtime plan — 2026-09-11

## Decision

Keep one canonical tiered library, but replace “save a summary near compaction”
with two separately testable gates:

1. a write gate decides whether a typed fact deserves durable memory;
2. a retrieval gate decides whether that fact is relevant to this exact task.

Compaction timing is only a useful trigger. It is not evidence that the text
available at that moment is correct, authoritative, current, or worth saving.

## What the false checkpoint proved

The 2026-09-11 checkpoint write completed at the right time. Its confirmation
then reconstructed memory health without the live global-memory root, HeLa state
path, process mode, retention profile, or bound repository. Default arguments
therefore described global memory and HeLa as off even though a direct
`get_memory_status` call showed the running state correctly.

This is an argument-loss bug after a successful mutation, not a stale-write or
compaction-timing bug. The native fix passes the live runtime context into the
confirmation and regression tests now compare the confirmation with the direct
health surface.

## Capture contract

Every candidate memory record should contain:

- exact repository identity;
- type: `owner_correction`, `constraint`, `decision`, `verified_outcome`,
  `verified_failure`, or `open_loop`;
- compact claim in the user's terms;
- authority and confidence;
- source locator, timestamp, and source hash where available;
- status: `active`, `superseded`, `contested`, or `resolved`;
- links to the decision or claim it supersedes;
- downstream tasks that would materially benefit;
- an expiry/review policy appropriate to its type.

The write gate must be allowed to return `NOOP`. It rejects raw transcript
dumps, repeated agreement, guesses, tool output, secrets, generated packages,
foreign-project facts, and claims already represented by a stronger active
record. A correction is written as a replacement relationship, never merely
appended beside the stale claim.

Before compaction, the host should offer a small candidate set: latest owner
corrections, unresolved decisions, verified changes, verified failures, and the
next bounded action. Deterministic validation then rejects missing scope,
authority, provenance, or supersession data. User review remains available for
promotion to core memory.

This adapts structured note creation and evolving links from
[A-MEM](https://arxiv.org/abs/2502.12110), compact salient-memory extraction
from [Mem0](https://arxiv.org/abs/2504.19413), and explicit store/retrieve/
update/summarize/discard operations from
[AgeMem](https://arxiv.org/abs/2601.01885). AnisGuard should keep its
deterministic permission and review boundaries rather than importing AgeMem's
learned controller.

## Retention and supersession

At rotation time, score active records using interpretable features:

- owner authority and verification strength;
- relevance to active or recurring work;
- successful downstream use;
- access frequency and recency;
- specificity and uniqueness;
- contradiction/supersession state;
- redundancy, noise likelihood, and archive/package origin penalties.

Core decisions and active owner corrections remain protected. Low-utility
generated associations can be retired reversibly; source evidence is not
deleted. This adapts the bounded, interpretable retention features in
[Selective Memory Retention for Long-Horizon LLM Agents](https://arxiv.org/abs/2606.29178).
Its benchmark numbers are not AnisGuard performance claims.

An obsolete-memory penalty is mandatory. Evaluation must count a retrieved
superseded fact against the system even if the model also finds the new fact.
That follows the failure exposed by the FAMA metric in
[Memora](https://arxiv.org/abs/2604.20006).

## Retrieval contract

Retrieval starts from the current request, exact repository, current task, and
active owner corrections. It then:

1. searches canonical source and active memory;
2. excludes release archives, extracted packages, generated outputs, recovery
   evidence, and foreign projects by default;
3. expands through explicit task/decision/supersession relationships;
4. groups ordered scores and stops at a material score gap instead of always
   taking a fixed top-k;
5. composes a user-selectable packet under a hard byte ceiling;
6. reports omitted high-scoring candidates, contradictions, and why it stopped.

Adaptive score-gap stopping is based on the design in
[Cluster-based Adaptive Retrieval](https://arxiv.org/abs/2511.14769). Its
reported token and latency improvements do not transfer to AnisGuard without a
local benchmark.

The local evidence allowance should expose practical bands—small project,
normal project, large multi-module task, and explicit custom bytes—while keeping
workflow depth independent. A 16 KiB hard ceiling is not accepted as a
universal default. The UI should preview estimated local bytes and candidate
count before save; provider tokens and billing remain separate.

## Evaluation before claiming AnisGuard helps

Run a pre-registered matched test:

- one required current decision exists only in a privacy-reviewed earlier
  exact-workspace conversation;
- canonical repository source cannot reconstruct it;
- the prompt, client, model, tool inventory, task version, and evaluator are
  frozen;
- lane A has AnisGuard unavailable;
- lane B has AnisGuard in `read_only` mode against a frozen memory snapshot;
- neither lane sees the success rubric;
- an independent evaluator scores task success, required-fact use, stale
  intrusion, unsupported claims, loops, latency, calls, local packet bytes, and
  provider-reported usage separately;
- raw task content is discarded only after the independent score and receipt
  are complete.

Start with one cheap matched pilot. Repeat or widen the matrix only if the task
isolates conversation access and the assisted lane improves useful behavior
without increasing stale or unsupported claims. Use the four competencies in
[MemoryAgentBench](https://arxiv.org/abs/2507.05257): accurate retrieval,
test-time learning, long-range understanding, and selective forgetting.

This is the honest answer to “should we finish it with AnisGuard off?”: use the
off lane as a control, not as a permanent product decision. `read_only` isolates
retrieval value; a separate frozen-seed experiment evaluates whether `learn`
improves later retrieval without memory pollution.

## HeLa process modes

| Mode | Associated retrieval | Writes learned associations | Use |
| --- | --- | --- | --- |
| `off` | No | No | lexical baseline and fault isolation |
| `read_only` | Yes, from existing state | No | stable evaluation and conservative use |
| `learn` | Yes | Yes | normal dogfood when association updates are wanted |

The native server reads this permission boundary at process start. Changing it
requires a new MCP worker so a query or ordinary settings save cannot silently
raise learning permission inside an established process. A new conversation is
not intrinsically required; current clients commonly own the worker lifecycle,
so a fresh client process is the reliable acceptance path until AnisGuard has an
explicit reviewed restart operation.

## MCP worker lifecycle

The current native server exits when its stdio input reaches EOF. Under the MCP
stdio lifecycle, the client owns the child process and should close stdin, wait,
then terminate and finally kill if shutdown does not complete. Six live workers
with open pipes therefore cannot truthfully infer that they are abandoned.

Do not add a blind idle timeout. A legitimate paused chat could be killed, and
client reconnection behavior is not yet proven. Implement in order:

1. report AnisGuard worker executable, PID, parent PID, repository, start time,
   memory, and ownership evidence;
2. preview a cleanup that becomes eligible only after the owning client closes;
3. stop only exact AnisGuard-owned residual workers and emit a receipt;
4. evaluate one authenticated localhost Streamable HTTP server shared by
   clients, with per-request repository scope, client identity, capability
   isolation, and deterministic shutdown.

Both the installed Codex CLI and current Antigravity documentation expose
remote/HTTP MCP configuration, so the shared-server design is viable in
principle. It is not implemented or accepted yet. See the MCP
[lifecycle](https://modelcontextprotocol.io/specification/2025-06-18/basic/lifecycle)
and [transport](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports)
contracts.

## Truth AnisGuard can reveal to users

The backend can surface these without claiming hidden model internals:

- installed client version and exact executable/config paths;
- configured, process-observed, protocol-responsive, client-loaded, package-
  provenance, and behavior-accepted state as separate evidence;
- exact repository binding and foreign-scope rejection;
- conversation source count, recency, selected sections, packet bytes, and
  source locators without exposing raw chats;
- repository/global tier health, reader/writer ownership, rotation, and drift;
- HeLa mode, nodes, edges, hubs, retirement, consolidation, and restart need;
- saved versus applied versus running workflow values;
- local evidence bytes versus provider-reported context/token events;
- bounded project-map metadata;
- client adapter/plugin catalogue, duplicate candidates, and version evidence;
- recovery preview, pre/post hashes, receipt, reverse, and panic deactivation;
- AnisGuard-owned worker count, parent, age, memory, and exact repository after
  the lifecycle surface is implemented.

It cannot reveal hidden chain of thought, exact provider billing, undisclosed
model state, arbitrary client internals, or client-loaded behavior that was not
observed through that client.

## Ordered implementation

1. Ship and fresh-process verify the corrected checkpoint confirmation.
2. Exclude packaged/generated artifacts from ordinary retrieval and rebuild
   affected indexes without deleting preserved archives.
3. Add typed capture candidates, `NOOP`, supersession, and obsolete-memory
   evaluation.
4. Add adaptive retrieval cutoff and user-selectable evidence bytes.
5. Run the matched off versus `read_only` causal pilot.
6. Add receipted owned-worker inventory/cleanup.
7. Evaluate authenticated shared localhost MCP transport.

Each stage keeps source/package proof, target-client proof, and useful behavior
acceptance separate.
