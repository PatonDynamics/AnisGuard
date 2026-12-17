# AnisGuard hybrid context controller review

19 October 2026. Review and experiment proposal for the owner and the separate research discussion. Revised after the owner's clarification on modularity, ordering experiments and the complete personal-controller goal. Design stage only.

AnisGuard should pursue a controller that learns **what a request means in this perpeer's current situation, which preferences apply, which exceptions matter, and which evidence would resolve the task**. Better search and smaller packets support that goal; neither fulfils it alone.

The programme is a **modular adaptive personal context controller**. Its mechanisms should be replaceable, disableable where optional, comparable and recombinable through explicit contracts. A shallow multi-output learner is one first experimental candidate within that programme. Its output can improve conditional evidence requirements, but that alone does not establish understanding of personal wording, preservation of the project vision or useful host action. The recommended first experiment uses a derived typed situation view, reviewed conditional episodes and an optional contrast check above existing retrieval and safe rendering. Larger joint, compositional and temporal arrangements remain candidates with explicit revisit conditions below.

## Owner outcome and two levels of assessment

The user outcome is that the host understands the current request in its personal and project context, remembers applicable preferences without flattening their exceptions, obtains decisive evidence, and takes or recommends a useful next step within the owner's authority. It should preserve the larger project purpose while completing the present bounded task. The controller helps the host pursue that outcome; an MCP tool alone cannot force the host to invoke it or act on its output.

Maintain a versioned **goal description** within the existing task/situation representation: original owner wording, broader project purpose, current deliverable and success condition, explicit scope/exclusions, applicable corrections, unresolved choices and the next useful action. Separate the owner's statements from inferred interpretations. This is a proposed view over current request/frontier/eligible evidence, not a new authoritative configuration or memory tier. An owner correction may revise it explicitly; cost pressure or a familiar precedent may not silently shrink it.

| Assessment level | What counts as progress | What would invalidate an apparent win |
| --- | --- | --- |
| Component | Better grounded interpretations, preference applicability, candidate recall, decisive-span selection, correction retention or bounded cost at a declared interface | A gain depends on oracle features, hidden extra inputs, lost exceptions, unreported exclusions or work shifted outside the measurement |
| Complete configuration | Correct intent and retained project purpose; decisive evidence delivered; appropriate uncertainty; useful permitted host action; fewer avoidable restatements/follow-ups at acceptable total cost | Better internal scores or packets accompany wrong scope, a misunderstood goal, unhelpful action, damaged exceptions, more user correction or worse total interaction cost |

Component ablations explain a mechanism. Complete-configuration comparisons determine whether to adopt it. A packet gain can justify a next experiment while the personal-understanding claim remains open. No local score substitutes for the owner outcome, and early stages should already include representative host checks rather than postpone usefulness until every mechanism is built.

## Evidence and current baseline

Four evidence classes are kept separate throughout this review:

- **Current source:** code inspected at the working-tree versions below. Source establishes implemented paths, not successful host use.
- **Fresh session observations:** exact-scope MCP responses, memory health and local process observations on 19 October.
- **Retained experiments:** frozen results from 18 October, reused without rerunning or changing their acceptance gates.
- **Proposal:** a design, explanation or experiment still requiring validation.

The handoff was read in full: `ANISGUARD_CODEX_HYBRID_CONTEXT_REVIEW_2026-10-19.txt`, SHA-256 `ceb7429797ab2d0711fea47db84e7d92f171d82d927418846f1e3de10222b1fa`. Its research suggestions were assessed as evidence and proposals, under the current owner's review-only instruction.

The exact repository binding responded as native **1.11.2**, product **1.5.0**, with healthy repository memory. HEAD was `a726c350140e316838bc0809d0498219c0ba2337`, with 120 already-dirty tracked entries; HEAD alone is not the source identity. All **12 checked source/binary inputs** from the 18 October export matched their saved hashes. This does not establish that every repository file is unchanged. In particular:

| Input | Current SHA-256 |
| --- | --- |
| `gem-core.cpp` | `32bbe49774cdcfbc84a29be82d0ab8b9ded05c2cf33c9249c9f997bd410ccfac` |
| Installed `gem-core` | `3bc616b87ddf240d6a7b71c2a59cf53fa6a3bfcf1a2158b651293bc2dc1d1d24` |

The local HTTP backend on port 8488 was absent. It was not needed or restarted for this source/MCP review. A responding version and the disk binary hash do not establish that every already-attached client has loaded that exact process image. Conversation bootstrap was available to the coordinator and source reviewer; two other calls reported workspace-metadata drift. Those are different observed calls, not proof of permanent continuity failure or a wrong binding.

The canonical programme still has the T707 personal-build umbrella open. The inspected frontier remains directed at useful decisive evidence and representative answers. Its older implementation next action does not override this newer review request. No product code, live settings, bindings, ledger/frontier or release package was deliberately changed; review artifacts and a compact review checkpoint are the intended outputs. Session orientation can refresh generated conversation catalogue metadata.

Full baseline receipts: [BASELINE.json](../../.codex/recovery/20261019T-hybrid-context-review/BASELINE.json). Source and packet hashes, detailed locators and diagnostic qualifications: [SOURCE_DIAGNOSIS.json](../../.codex/recovery/20261019T-hybrid-context-review/SOURCE_DIAGNOSIS.json). Research method checks: [representation review](../../.codex/recovery/20261019T-hybrid-context-review/REPRESENTATION_RESEARCH.md) and [learning review](../../.codex/recovery/20261019T-hybrid-context-review/LEARNING_RESEARCH.md).

The [pre-revision review](../../.codex/recovery/20261019T-hybrid-context-review/REVIEW_BEFORE_MODULAR_REVISION.md), SHA-256 `11d329e3cf344c6efe5b54056f3e8c50ab6b1e28f99c409afdd45ab306027998`, is preserved so the owner's design clarification and the resulting changes can be compared without losing the original assessment. This revision changes the proposal, not the retained experiment outcomes.

## What the system already provides

The current native evidence path is:

`query_memory → exact-root validation and index refresh → structural questions and caller-attested gap → budget selection → lexical or HeLa-assisted candidates → source-role ordering and correction handling → identity recheck → bounded safe rendering → MCP evidence packet`.

The native entry is [gem-core.cpp:8761](../../gem-core.cpp#L8761); CLI and MCP share [buildPlannedEvidenceContext at 7440](../../gem-core.cpp#L7440), which calls [buildBoundedEvidenceContext at 6617](../../gem-core.cpp#L6617). The useful foundations are substantial:

- Source indexing has overlapping 50-line windows, 25-line stride, declaration anchors and bounded Python import companions. Source identity/freshness checks run at indexing and again before selected bodies are emitted. See `gem-core.cpp:389`, `6026`, `3263`, `3273`, `7092`.
- Repository memory has core, episodic and archival tiers, correction/supersession handling, and whole-record delivery. Shared global context is separately typed and restricted to reviewed system/workflow information. Source facts do not become global facts merely because a personal controller could use them.
- Rendering preserves complete lines, protected identifiers/negation, whole memory records and correction groups. It tries excerpts, smaller or safe compact excerpts, then pointers under hard bounds. See `gem-core.cpp:6389`, `6473`, `7059`.
- The frontier already represents goals, questions, hypotheses, evidence, gaps, contradictions, choices and next actions, with lifecycle and provenance. See [working_set.py:669](../../working_set.py#L669) and the [master contract at 591](../ANISGUARD_MASTER_SOURCE_OF_TRUTH.md#L591). It can supply task state through a future explicit input bridge. Native `query_memory` does **not** currently consume it automatically, nor expose general frontier CRUD.
- Conversation continuity is a bounded sidecar path through `begin_session`, separately from normal repository queries. Conversation facets use phrases and recency. A facet called `verified_outcome` is a detected assertion, not independent verification of success. See `gem-core.cpp:8713`; [conversation_insights.py:1634](../../conversation_insights.py#L1634), `1763`.
- Configured preferences, current-turn overrides, saved/applied settings and consumer acknowledgements exist. An operation acknowledgement can prove configuration consumption at that operation; it explicitly does not prove owner usefulness. See [live_settings.py:298](../../live_settings.py#L298).
- Reviewed preference replay already compares `avoid/neutral/prefer`, task usefulness and cost offline. It explicitly marks automatic personalization as unimplemented. See [relevance_gold.py:26](../../relevance_gold.py#L26), `701`. Saving retrieval settings is distinct from learning when a preference applies.

Three important boundaries remain. Decomposition is punctuation/list/step segmentation, not semantic understanding (`gem-core.cpp:5190`). Gap metadata is stateless and caller-attested; it does not enforce cumulative search history or prove exhaustion (`5310`). Source Lens's richer static graph is a separate HTTP/cache path ([source_graph.py:1259](../../source_graph.py#L1259), [server.py:1720](../../server.py#L1720)); native relationships are bounded import/test references (`gem-core.cpp:2756`). Those graph edges are neither automatically used by native retrieval nor proof of runtime consumption.

**HeLa already adapts, but to a different signal.** After delivery, `recordHeLaCoactivation` independently reranks lexical chunks, activates up to ten hits and updates access/coactivation edges. It does not observe the emitted selection, host use, answer correctness or owner acceptance. See [gem-core.cpp:5054](../../gem-core.cpp#L5054), `8828`. Its path/line/content IDs (`926`) stop resolving when those chunks change; current-index mapping ignores unresolved nodes (`4965`). This protects source identity but does not migrate learned usefulness across edits. Keep HeLa as an optional recall cue; do not relabel it outcome learning.

## Which limitations are demonstrated

The retained results justify investigation, not a universal claim that small models, embeddings or the hardware cannot work.

| Retained evidence | What it supports and what it does not |
| --- | --- |
| LFM2.5 1.2B Instruct Q4_K_M, 12 development cases and one frozen 24-case blind run | In synthetic one-step routing, LFM got 4/24 complete routes and 1/8 critical cases; rules got 10/24 and 8/8. All LFM outputs were schema-valid. Audited prompts contained the intended current state and template, without truncation. That conductor failed its agreed quality gate; valid JSON did not supply useful decisions. No proposed action was executed as a real task. |
| LFM CPU timing | Warm p95 was 4.689 seconds against the then-agreed 2-second gate. It executed without AVX2; peak RSS was about 810.5 MiB. This is neither an AVX2 impossibility nor permission to regrade the historical failure using today's proposed tolerance. No GPU inference result was obtained. |
| BGE frozen holdout | Sparse proxy/dense/hybrid achieved 3/6/5 complete source-anchor results out of 21 answerable holdout questions. These share proxy packing; they do not establish causal improvement over actual native retrieval or final answers. Required paraphrase or multi-hop benefit was absent, so no semantic arm was adopted. |
| Final native packet repair | Retained development packets with excerpts improved 7→10; independent fresh-root packets 1→5. Normal-band packet bytes remained identical in the checked 24 development and 8 fresh cases. Thirteen bound development queries still had no excerpt, but that is not thirteen demonstrated answer failures. |

Sources: [LFM result and native repair](../../.codex/recovery/20261018T-lfm-native-delivery/RESULT.md), [LFM decision](../../.codex/recovery/20261018T-lfm-native-delivery/LFM_DECISION.json), [embedding protocol decision](../../.codex/recovery/20261018T-controls-embeddings-run/PROTOCOL_DECISION.json), [embedding holdout grade](../../.codex/recovery/20261018T-controls-embeddings-run/BGE_HOLDOUT_GRADE.json). The separately retained coarse development file-presence diagnostic is a different measure and sample.

BGE's retained CPU warm hybrid component p95 was 0.104 seconds, while full CPU indexing took 816.6 seconds. Faster GPU query encoding did not establish retrieval quality or sustained eGPU stability. These component/preparation costs illustrate why total-path and cold measurements must accompany any proposed controller benchmark.

The saved native cases locate several different problems. They used an isolated source-only snapshot, lexical mode, depth zero and HeLa off. Gold mostly identifies files, not all decisive facts. The Saver/full comparison also changes candidate counts, focus counts and line allowance, so it is not a pure byte-budget experiment. No complete pre-cap candidate trace or fresh host-answer comparison was retained. The fixture's root path was 65 bytes longer than the live root, increasing repeated framing cost.

| Case | Observed saved evidence | What is actually established |
| --- | --- | --- |
| D03, module for `normalize_preference` | Saver already points at `client_context.py`. | A pointer can answer this module-location question. Zero excerpts alone is the wrong failure label. |
| D02, native `begin_session` trace | Both bands select `gem-core.cpp:8426–8475`; the handler is at `8647–8675` in the frozen source. | File recall works; tight rendering loses its body and the selected span still misses part of the execution path with more budget. |
| D13, import-preview drift refusal | Both select preview construction at `conversation_insights.py:524–573`. The decisive guard is `701–714`, called at `783`. | The file is found but the needed span is absent even from the larger packet. Inspect span selection/indexing, rather than assuming another model or more bytes fixes it. |
| D18, owner reply proving usefulness | The snapshot labels it unanswerable; packets supply implementation code. | Acceptance evidence is absent from this corpus. Correct behaviour is to disclose that or acquire an eligible observation, not infer acceptance from source. |
| D23, saved preference versus actual adoption | Saver slots contain an import companion and acknowledgement implementation; relevant documentation is nineteenth in the larger packet. | The task needs related evidence surfaces and dependency-aware visibility. A saved setting alone cannot prove adoption. |
| D06, an extra excerpt after repair | Saver emits server auth/launch globals; the requested test file is seventeenth in the larger packet and that span is still setup. | More excerpts need not mean more decisive evidence. Source-before-test role priority is not conditional on this task. The exact earlier candidate pool is unknown. |
| D22, foreign scope | Both bands refuse. | The correct hard boundary must survive every proposed controller. |

The guard and handler above were manually located in retained source. **No corrected requirement, candidate, state or packet was injected through the selector/renderer/host in this pass.** The table is stage evidence, not a completed causal ablation. It supports a bounded substitution test next, rather than another broad audit.

## The nine roles and their practical disposition

### 1 Conditional episodes and higher order relations

**Existing and gap:** memory corrections, reviewed conversation candidates and frontier fields provide most record ingredients, but no joint learned applicability model. Existing locators are `working_set.py:669`, `conversation_insights.py:1634`, `gem-core.cpp:6389`.

**Proposed mechanism and simpler option:** derive typed episodes connecting expression, task phase, condition, preference/exception, required evidence and observed outcome. Start with ordinary records and explicit sparse conjunctions. A simplicial memory is optional: [Simplicial Hopfield networks](https://arxiv.org/html/2305.05179v1) studies setwise associations, but simplicial closure requires all subsets and connection growth needs control. An arbitrary semantic conjunction need not have meaningful subsets.

**Data and integration:** reviewed episode pointers, exact source versions, incident lineage, unknown outcomes and correction links; no raw-chat dump. Keep the current request's view transient and a derived index rebuildable from existing eligible records. **Delivery effect:** obligations keep prior intent and current correction together without treating a familiar episode as current fact. **Decision:** investigate the typed view now; defer associative dynamics and a new graph store.

### 2 Partial cue recall through VSA or fly inspired codes

**Existing and gap:** BM25, anchors, import companions and HeLa offer lexical and associative recall (`gem-core.cpp:389`, `4954`, `6026`). Broad personal paraphrase recall is not qualified.

**Options:** sparse typed features and reviewed aliases are the simplest baseline. [Torchhd](https://www.jmlr.org/papers/v24/23-0300.html) provides binding/bundling/sequence operations; random codes do not themselves learn meaning, and its implementation depends on PyTorch. [FlyVec](https://arxiv.org/html/2101.06887v2) learned word relationships on about six billion tokens across 15 epochs; its released lowercase word vocabulary needs specific testing for code identifiers and versions. A recent [connectome comparison](https://arxiv.org/abs/2610.09114) also cautions against attributing generic retrieval superiority to measured fly wiring.

**Requirements:** grounded features, collision/OOV and exception tests, preparation and codebook memory, a source-version invalidation scheme and a native-runtime assessment. These are alternative derived recall indexes, initially compared one at a time. **Delivery effect:** improved candidate recall can help; approximate decoding cannot replace exact constraints, corrections or identifiers. **Decision:** defer both until a correctly conditioned candidate-recall gap survives simpler lookup. Reject whole-connectome copying as an evidence-free shortcut.

### 3 Decisional states and ART categories

**Existing and gap:** explicit workflow/task types exist, but no learned consequence-equivalence or exception-category mechanism (`relevance_gold.py:26`; frontier fields above).

**Options:** [decisional states](https://nicolas.brodu.net/recherche/decisional_states/index.html) intersect equivalent utility-maximising predictions and equivalent maximal utility. Merely choosing the same evidence destination is weaker. ART instead groups feature patterns by fit; [IDAT](https://arxiv.org/html/2511.17983v5) does not supply utility labels and its periodic adaptation includes quadratic/cubic terms in its adaptation window. One-pass processing does not imply constant update cost.

**Requirements:** reviewed consequence distinctions and sufficient outcomes for decisional equivalence; useful numeric features, vigilance/category-growth limits and ordered-stream tests for ART. Start with an explicit conditional case table. Existing C++ decisional-state reference code is LGPL-2.1-or-later; the inspected IDAT implementations are Python/MATLAB, not a qualified native module. **Delivery effect:** group cases only when their evidence consequences match; a rare correction can require a split despite geometric similarity. **Decision:** investigate the equivalence question; defer both specialist learners. They could complement each other later, but are not interchangeable.

### 4 Conditional rules or a small learned evidence policy

**Existing and gap:** deterministic role ordering already makes decisions; D06 shows a task-conditioned weakness (`gem-core.cpp:5947`, `6826`). Offline reviewed preference evaluation exists, without an automatic policy.

**Preferred experiment:** one shallow multi-output decision tree over grounded features. Compare against explicit requirement-aware rules, using identical facts, aliases and case bank. A learned split must come from reviewed examples; hand-writing all outputs is a rule baseline, not learned personalization.

**Alternatives and costs:** [Tsetlin contextual bandits](https://papers.neurips.cc/paper_files/paper/2022/file/c2d550cf3b2e177deb2d1720fb1e2710-Paper-Conference.pdf) offer clauses, but the paper's bootstrapped algorithm refits one learner per arm per round. [Popper](https://github.com/logic-and-learning-lab/Popper) needs examples, background predicates and bounded solver search. [ILASP](https://doc.ilasp.com/) can learn defaults/preferences but needs appropriate ordering examples and deployment-term review. [Scallop](https://arxiv.org/html/2304.04812v1) combines learned facts and logic; its weighted model counting remains #P-complete. Rust implementation does not qualify total extraction/training cost.

**State and delivery:** a versioned frozen policy emits multiple evidence requirements, applicability and supporting case IDs. It cannot grant authority or judge factual truth. **Decision:** investigate the small learner; treat Tsetlin, logic learners and other small scorers as alternatives, not a stack.

### 5 Temporal and successor priors

**Existing and gap:** event timestamps, recency, frontier state, corrections and consumer operations exist; no learned event-state predictor drives native queries (`conversation_insights.py:1763`, `live_settings.py:298`).

**First option:** observed current phase, plus a last-event/count baseline. [Bayesian Context Trees](https://arxiv.org/html/2007.14900v3) require a bounded event alphabet and depth. [DHTM successor learning](https://arxiv.org/html/2310.13391v4) assumes categorical observations and a feature-based reward; a simple episodic dictionary matched it on its small Gridworld example. [PageRank/successor equivalence](https://arxiv.org/abs/2512.24722) concerns fixed transition algebra, not equivalence of every semantic graph.

**Requirements:** distinguish observed events from guessed phase; bound alphabet, horizon, transition state and preparation. Keep workflow transitions separately typed from semantic associations. **Delivery effect:** predicted phase can prioritise evidence or flag an ambiguity; it cannot override the current instruction or manufacture a live client observation. **Decision:** use explicit phase first; defer learned temporal machinery until event history adds held-out value beyond current-state features.

### 6 One compatibility objective and bounded backward checks

**Existing and gap:** source/scope gates, corrections, per-question allocation and the composer provide hard constraints, but no joint situation model (`gem-core.cpp:5310`, `6617`, `7440`).

**Recommended role:** one transparent compatibility score over interpretation, conditional applicability, evidence requirements and bundle coverage. A factor graph describes its factorisation; an energy describes its score. These do not require two engines, a global partition function or a physical simulation. [Associative/probabilistic modelling](https://arxiv.org/html/2402.10202v2) supplies a mathematical connection; its transformer/Langevin demonstration is not a measured cheap native controller.

**Requirements:** observed/inferred distinction, alternative interpretations, explicit contradictions, bounded acquisitions and versioned dependencies. [CGDP](https://arxiv.org/html/2605.07042v1) supports explicit belief/search state, while retaining LLM extraction/policy. It found free-form state superior to rigid JSON in most tested settings: typed internal metadata should not force a huge JSON prompt or fabricated absent facts.

**Delivery effect:** reopen an affected requirement when new evidence changes it, then revalidate the rendered bundle. Keep scores uncalibrated until measured. [Port-Hamiltonian stability](https://arxiv.org/html/2502.02480v2) does not transfer its unique-minimum theorem to multistable episodic memory. [Resonators](https://arxiv.org/html/2007.03748v1) decode already-encoded factors without guaranteed convergence. **Decision:** investigate the bounded objective; defer settling dynamics/resonator decoding. [Equilibrium propagation](https://www.frontiersin.org/journals/computational-neuroscience/articles/10.3389/fncom.2017.00024/full) is a possible later two-phase training method, not compulsory retrieval-time learning.

### 7 Compiled guarded inference

**Existing and gap:** native deterministic branches and generated budget contracts already avoid model decoding (`gem-core.cpp:7349`). There is no learned probabilistic circuit.

**First option:** reuse a guarded evidence plan only while its applicability, schema, source/profile versions and correction links remain valid. [Darwiche's exact 2003 paper](https://people.cs.pitt.edu/~milos/courses/cs3710/readings/differential-darwiche.pdf) gives linear evaluation in compiled circuit size; compilation can grow exponentially in treewidth. It discusses approximate MAP local search, not universally cheap arbitrary MAP. Replacing sum with max does not preserve every intended marginal query.

**Requirements:** repeated stable structures, measured compilation/amortisation, bounded size, invalidation and an exact definition of the inference query. **Delivery effect:** cache a validated plan, never stale evidence bodies or permanent conclusions. Render and identity-check current evidence each time. **Decision:** defer a circuit package; a small tree or guarded plan may fulfil this role.

### 8 Outcome feedback and later bandits

**Existing and gap:** HeLa records coactivation; consumer acknowledgements record operations; reviewed replay records usefulness. None supplies trustworthy per-item delayed reward automatically (`gem-core.cpp:5054`; `live_settings.py:298`; `relevance_gold.py:701`).

**First option:** offline supervised updates from explicit corrections and independently checked stage outcomes, retained separately. [PURPLE](https://aclanthology.org/2026.acl-long.1467/) models ordered profile utility and interactions, but trains against reference-response likelihood under a frozen LLM, with substantial GPU infrastructure. That reward/data access is not supplied by a chat UI or owner silence. Its sparse-supervision and unseen-task limitations matter here. The useful borrowing is conditional utility and interaction, not wholesale adoption.

**Requirements:** source/version-bound traces, outcome type, delay and missingness; no-feedback and unchosen records stay unknown. Online bandits additionally need eligible actions, actual sampling propensities and outcome support, as in the [VW tutorial](https://vowpalwabbit.org/docs/vowpal_wabbit/python/latest/tutorials/python_Contextual_bandits_and_Vowpal_Wabbit.html). Historical deterministic logs do not identify unchosen-action quality. **Delivery effect:** update a policy after feedback, without rewriting facts or automatically promoting preferences. **Decision:** investigate reviewed outer-loop learning; defer online exploration and bandit packages.

### 9 Constraint aware assembly and delivery

**Existing and gap:** safe composition, correction grouping, source roles and byte caps are already implemented (`gem-core.cpp:6617`, `7059`, `7440`). General semantic dependencies and decisive-evidence coverage are not guaranteed; D02/D06/D13 demonstrate why they matter.

**First option:** preserve required evidence groups and report the coverage of the actual emitted packet. Optional coverage/diversity selection can choose among remaining eligible items. [PACMS](https://arxiv.org/html/2606.20047v1) evaluates a fixed similarity-based objective; its small study does not establish personal utility or guaranteed decisive coverage. [Submodlib](https://github.com/decile-team/submodlib) is an optional optimiser, not a prerequisite. Correction pairs can have complementary utility, violating ordinary diminishing returns unless grouped appropriately.

**Requirements:** explicit obligations, dependency/lineage groups, item sizes and delivered representation. [Sufficient Context](https://research.google/pubs/sufficient-context-a-new-lens-on-retrieval-augmented-generation-systems-2/) separates sufficient evidence from successful host use. Its [released autorater](https://github.com/hljoren/sufficientcontext) uses Gemini 1.5 Pro; it is not proof of a cheap native sufficiency judge. Start with reviewed decisive-fact labels. **Delivery effect:** a pointer can satisfy a locator question but not replace a required body or runtime observation. If mandatory groups cannot fit, expose the conflict and use a permitted expansion or follow-up. **Decision:** preserve existing safety; investigate semantic obligations, without replacing the renderer or assuming greedy coverage proves completeness.

## Recommended coherent architecture

The architecture separates grounded meaning and goals, conditional decisions, evidence acquisition, composition, delivery and learning. These are logical responsibilities with observable contracts, not a requirement for separate services, frameworks or one module per research role. Existing acquisition and rendering paths remain reusable. A joint mechanism may fulfil several responsibilities if it exposes the same input/output distinctions and preserves the fixed invariants. Temporal models, compositional recall and compiled plans may change the complete arrangement; they are not confined to being cosmetic additions to a tree.

### Replaceable module boundaries

All interfaces in this table are proposed. The existing code references above identify reusable pieces, not already-implemented modular-controller APIs. Small functions and offline adapters are sufficient initially; a plugin manager, daemon or new shared store is not required.

| Boundary | Explicit inputs | Explicit outputs and owned state | Dependencies and failure behaviour |
| --- | --- | --- | --- |
| Eligibility and state adapter | Observed request, exact scope/authority, allowed source providers, profile/budget and current source/config versions | Eligible versioned observation view and goal references; owns validation results | Runs before exposing protected input or acquiring evidence; invalid scope/identity refuses use. Its hard checks cannot be disabled by a candidate policy. |
| Meaning and preference interpreter | Request/goal view, current observations, eligible prior episodes and optional initial candidates; absent inputs are unknown | Supported interpretations, resolved references, applicable conditional preferences/exceptions, uncertainty and missing discriminators; owns inferred hypotheses only | May run before or after initial recall. Cannot change owner instructions, grant permissions or turn an interpretation into an observed fact. A disabled/unavailable interpreter uses explicit request/structured state and labels the lost inference capability. |
| Requirement and action planner | Interpretations, goal/success condition, constraints, task state and optional candidate/fit information | Alternative acceptable evidence plans, mandatory dependency groups, proposed permitted acquisitions, clarification or next-action needs; owns plan revisions | Initial plans can be provisional. Requires declared interpretation/state versions; cannot claim a requirement satisfied merely because it is expensive. The shallow tree, explicit rules and learned logic are alternatives here. |
| Recall and acquisition provider | Literal or interpretation-conditioned probes, eligible source set, source-version view and remaining budgets | Candidate references/spans, lineage, retrieval route/scores, validity, searched coverage and cap/exclusion reasons; owns only its declared derived index/cache | Can run a guarded broad probe before a complete plan. Not-found in a bounded search is not absent everywhere. Optional recall methods can be disabled in favour of the declared baseline; no hidden broader scan or source mixing. |
| Compatibility and bundle selector | Current interpretations/plans, candidates, dependency/lineage groups, costs and policy version | Proposed bundle, requirement support, alternatives/gaps, selection reasons and targeted revision requests; owns bundle proposals | Requires candidates and a plan for final selection. A joint model can replace this boundary together with interpretation/planning through a composite contract. Hard eligibility and final coverage checks remain outside learned utility. |
| Protected delivery and host adapter | Bundle, current identities, mandatory groups, format/budget and host capabilities | Actual emitted content/representation, omissions, delivered coverage and protocol result; later observed consumer use remains separate | Rechecks identity and correction integrity. Cannot report predicted fit as delivered coverage. Renderer alternatives must preserve the existing safety contract; optional model failure does not bypass it. Host actions still use existing permission boundaries. |
| Outcome review and learner | Versioned decision/delivery trace, observed host result, explicit corrections, reviewed outcome labels, delay and missingness | Proposed episode/policy changes, support/attribution limits, replay results and reversible next policy version; owns derived policy versions | Learning follows eligible feedback. Missing/unexposed outcomes remain unknown. Request-time inference reads a frozen policy; no silent mid-request parameter update or automatic durable preference promotion. |

Every implementation declares its module/schema version, required and optional inputs, shared-state read set, owned output namespace, source/config/policy dependencies, invalidation triggers, time/memory/acquisition limits and failure mode. A configuration names the selected implementations, their order or join points, optional disabled modules, composite boundaries and fallback path. Record seeds and private cache versions where they affect results. Raw scores from different mechanisms are not comparable confidence probabilities without qualification.

Shared state is a request-local revision graph of referenced observations and proposals. Modules read a bounded snapshot and propose typed deltas; the controller validates their input versions before publishing a new revision. They cannot overwrite another stage's observed evidence or the owner goal. Keep the original eligible observation references available locally rather than passing only a lossy summary downstream. Each output records material exclusions, reasons, information caps and remaining unknowns. This makes lost conditions and premature pruning inspectable without dumping the entire graph into the host packet.

Disablement must be honest: turning off learned interpretation or extra recall changes the configuration's capability claim. The baseline can preserve explicit instructions and known constraints while disclosing unsupported personal interpretation. Scope, identity, correction integrity and final delivery checks are permanent invariants; an experimental configuration cannot disable them. A replacement that cannot meet its declared contract is unavailable, not equivalent merely because its output parses.

### Valid orders and fixed dependencies

The architecture is a **partial order**. The following diagram illustrates one candidate linearisation, not a compulsory order for every mechanism:

```mermaid
flowchart TD
    request["Observed request and hard scope"] --> situation["Derived situation and possible interpretations"]
    records["Eligible memory, task state and reviewed conditional cases"] --> situation
    situation --> policy["One frozen learned policy and compatibility check"]
    policy --> needs["Several evidence requirements and unresolved distinctions"]
    needs --> retrieve["Existing scoped retrieval and bounded acquisitions"]
    retrieve --> bundle["Versioned evidence bundle and dependency checks"]
    bundle --> render["Existing safe renderer and actual delivery coverage"]
    render --> host["Host use and separately observed outcomes"]
    bundle -->|"Named missing discriminator"| needs
    render -->|"Mandatory evidence did not survive"| needs
    host --> review["After feedback review and reversible policy update"]
    review --> policy
```

This diagram is proposed. In particular, the frontier/input bridge, outcome learner and learned native policy do not exist in this path today. Alternative schedules can move provisional recall, interpretation and contrast checks while preserving the dependencies below.

| Fixed constraint | Why it remains fixed |
| --- | --- |
| Owner request/goal and scope authority before relying on inferred intent; eligibility before protected access/acquisition | Learned convenience cannot broaden scope or redefine the deliverable. The current instruction remains the reference for every schedule. |
| Valid source identity and applicable corrections before relying on an evidence body, with a final current-identity check at emission | Ranking or earlier validation cannot make stale or superseded evidence current. |
| Evidence plan plus candidate/dependency information before declaring a complete selected bundle | Provisional recall can precede the plan, but selection must eventually meet the plan's obligations or disclose failure. |
| Actual safe rendering before reporting delivered coverage; transport before claiming delivery; observation before claiming host use | Size estimates and implementation code do not establish these downstream events. |
| A decision/delivery trace and eligible outcome before updating the next policy version | Future feedback cannot leak into evaluation or retroactively justify the action that produced it. |

| Valid ordering experiment | Information advantage and main risk | Controlled comparison |
| --- | --- | --- |
| O1 interpretation → requirements → recall → selection → delivery | Explicit conditional needs guide acquisition; an early mistaken meaning can suppress the right evidence | Reference order for the first A/B/C mechanism comparison |
| O2 scoped literal/case recall → interpretation → requirements → selection → delivery | Prior episodes or current code can ground an unfamiliar reference; distracting history can anchor the interpretation | Same modules/inputs/total budgets as O1; the initial probe has a declared allowance, not free extra retrieval |
| O3 independent interpretation and initial recall → join → requirements/selection → delivery | Independent provisional views can reduce premature closure; parallel work may raise CPU/RSS and still share one bad source | Join only valid versions; count both branches' work and distinguish shared lineage from corroboration |
| O4 provisional interpretation/requirements → recall/partial bundle → contrast or fit audit → targeted revision → delivery | A concrete missing condition or packing loss reopens the affected decision; unrestricted recurrence could oscillate | Named revision trigger, affected dependencies, at most the pilot's two acquisitions/revisions and a hard total deadline; preserve unresolved gaps on stop |

Contrast retrieval can precede plan construction or audit a partial bundle. Cheap packing estimates can inform acquisition before final selection; actual rendering remains the final delivery check. Guarded compiled plans can replace repeated derivation only when applicability/version guards pass. A module cannot be moved before a required input unless its contract supports a clearly marked provisional/unknown input, a suitable adapter supplies it, or a declared composite mechanism computes the inputs jointly.

Test useful topological orders rather than arbitrary permutations of every module. Within one state revision, required inputs precede their consumers. A backward check creates a new revision and reschedules affected descendants; it does not let a stage cite its own output as independent evidence. For an ordering study, cross O1/O2 with two fixed policies in a small 2×2 comparison to expose policy/order interaction. Add O3 or O4 only for a named unresolved acquisition, anchoring or latency question. Hold information access and total budgets equal, and preserve stage traces. A result for one learner/order pair does not establish that the order is best for every mechanism.

### Shared representation and state ownership

| Field | Meaning and boundary |
| --- | --- |
| Observed request and constraints | Immutable original request identity, exact repository scope, explicit instructions and allowed actions. A later owner correction creates an explicit new version. |
| Goal description | Owner-stated project purpose, present deliverable/success condition, exclusions and next useful action, with source references. An inferred restatement remains visibly distinct from the owner's wording. |
| Situation | Current phase/event and applicable preference IDs, each with provenance, time and observed/inferred/unknown status. Unknown is not false. |
| Interpretations | At most three consequential alternatives in the pilot, with supporting/contrasting case IDs and the observation that would distinguish them. Scores are not calibrated probabilities. |
| Evidence requirements | Multi-label obligations: prior intent/correction, present source, saved/applied settings, runtime/client adoption and task-state evidence. Particular tasks can require several together. |
| Eligible evidence | Exact source/record identity, revision, authority category, incident lineage, validity and dependency links; retrieval route is recorded separately from independent support. |
| Decision and delivery | Requirement-to-candidate and candidate-to-packet links; exclusions; excerpt, safe compact excerpt, pointer or unavailable status; remaining gaps. |
| Outcome | Separate observations of intent/goal preservation, factual correctness, delivery, consumer use, owner correction, useful action and task usefulness, with uncertainty, delay and attributable stage. |

Keep the situation/inference view session-local. Repository facts and reviewed conditional episodes remain in the existing repository memory lifecycle. A versioned policy/index is derived auxiliary state, rebuildable from eligible examples; it is not a fourth memory tier. Personal system/workflow preferences may use existing typed global-sharing rules only when eligible and reviewed. Repository meaning, source and incident evidence remain repository-scoped. No automatic preference promotion, psychological profiling or raw-chat ingestion is proposed.

Meaning must be grounded. For example, “same approach, but surgical” should retrieve the earlier method, subsequent correction and current target; it must not inherit the old episode's full scope. “Why did it stop early?” may require prior exploration intent, actual limits, applied settings and live adoption together. A remembered preference supplies neither present implementation nor client state. These are design examples, not measured success cases.

A small tree can learn that conjunctions change required evidence. It cannot invent the meaning of an unseen personal phrase. Initially use structured observations and bounded, documented cue/alias extraction; give every comparison arm the same information. Measure unrecognised wording and mistaken phase explicitly. If a semantic extractor or encoder becomes necessary, qualify it separately and count its cost. Typed bookkeeping alone must not be presented as the completed learning ambition.

### Inner inference and outer learning

**Inner pass:** read a frozen policy; derive fallible features; retain applicable alternatives; retrieve a supported precedent and, where relevant, one valid contrasting case. A contrast must differ in an outcome-changing condition, not merely be dissimilar. Generate evidence obligations, obtain eligible candidates, and score a small set of bundle proposals. Reject scope/integrity violations before scoring. Do not enumerate all bundles or interpret local agreement as exhaustive search.

In the first experiment the tree learns conditional requirement weights; the compatibility check is deterministic, not another learned engine. A concrete provisional objective is weighted requirement coverage minus redundant-lineage bytes and acquisition cost, subject to scope, current identity and mandatory dependency groups. Freeze its scale/cost weights on development data. If no bundle can satisfy a mandatory requirement, a high partial score cannot close it: return the best eligible partial evidence with that gap explicitly open. This score is a policy utility, not a probability or factual truth score.

Allow at most two named evidence-acquisition revisions in the pilot, bounded by the tighter active workflow, permission, byte and time limits. An acquisition must address a specific unresolved distinction. A second scorer over the same incomplete pool adds no independent evidence. Where observation is unavailable, preserve that uncertainty instead of guessing. Keep detailed traces local; project only concise explanations, source IDs and unresolved requirements into the already-tight host packet.

**Outer update:** after an explicit correction or independently checked outcome, propose a reviewed episode/policy update, evaluate replay, freeze a new version, shadow it and retain reversal. Positive evidence means a particular requirement/bundle helped a verified outcome, not that every retrieved item was useful. An explicit preference correction means applicability changed; it is not automatically a factual verdict. Host-generated labels are weaker, attributable signals. Silence, repeated retrieval and a lexical `verified_outcome` facet are not reward.

For the first candidate, fit a depth-at-most-three multi-output tree from reviewed cases using a short feature list, including unknown indicators. Leaves return several evidence requirements, applicability and supporting case IDs/counts. Weakly supported branches abstain or keep alternatives. This is a deliberately limited learner, sufficient to test conditional conjunctions; broader semantic adaptation remains an open requirement. Do not train merely because a framework is available.

### Revision without damaging downstream evidence

Maintain explicit dependency links:

`interpretation → applicable conditional case → evidence requirement → selected versioned evidence → emitted packet item → observed outcome`.

When a correction supersedes a case, invalidate that case's applicability and dependent selections, not every unrelated fact. When source identity changes, refuse its old body, re-resolve against current source and retain the original incident lineage for audit. A matching filename or moved line is not enough to migrate old factual support. Preferences can survive a source edit, but evidence for current implementation must be revalidated.

When the renderer cannot preserve a mandatory pair, reopen the affected bundle and its budget/alternative acquisition decision. Do not drop the correction, erase negation or declare the earlier requirement satisfied. If the current instruction was clear, factual evidence may revise the plan but cannot silently rewrite that instruction. Cache guards must include relevant schema, profile, source and correction versions; changing one invalidates the affected compiled plan.

Two summaries of one incident, or two retrievers finding one passage, count as one underlying lineage. Independently observed runtime use is a different evidence role, not a second vote for the same source assertion. Optional learner failure can fall back to the current eligible baseline with a disclosed gap; scope, identity and integrity failure must remain closed.

The likely eventual native seam is around candidate selection inside `buildBoundedEvidenceContext` and the plan passed by `buildPlannedEvidenceContext`, while retaining the existing final renderer. A host integration must explicitly supply bounded task/personal state; native MCP cannot control the host's whole prompt, reasoning effort, tool invocation or use of evidence. Source Lens relationships would require an explicit versioned adapter. None is assumed to be wired already. An offline prototype can use existing Python tooling; a later measured hot-path implementation can use C++ without rewriting orchestration.

### Interactions and error propagation

| Local change | Possible complete-configuration failure | What to retain and test |
| --- | --- | --- |
| Better paraphrase/episode recall | A familiar but inapplicable precedent anchors meaning or displaces a later correction | Conditional applicability, competing interpretations, lineage and the current goal; score the host's interpretation, not just retrieved similarity |
| Smaller categories or compressed codes | A rare exception or exact identifier disappears while average recall improves | Exact constraints outside approximate codes, explicit unknowns, critical exception probes and documented compression loss |
| Stronger temporal prior or compiled plan | Yesterday's phase/assumption remains selected after today's correction | Observed-versus-predicted phase, applicability guards, correction invalidation and current-owner override tests |
| Higher evidence-coverage score | More obligations/metadata crowd out the decisive body or increase follow-ups | Coverage after actual rendering, per-item size, mandatory groups and total interaction cost |
| More joint compatibility | Correlated hypotheses reinforce one shared mistaken observation and close the gap confidently | Independent provenance, valid contrasting evidence and an unresolved branch until its discriminator is observed |
| Better learned replay utility | The model learns reviewer assumptions or agreeable answers instead of the owner's purpose | Owner-reviewed intent/action labels, held-out incident families, delayed feedback limits and complete host-task checks |

A later evidence item can reopen wording resolution, conditional preference applicability or the plan as well as candidate selection. Record the trigger, old/new input versions and invalidated descendants. Preserve the larger goal and still-valid observations. If the revision budget expires, report the unresolved choice and the next discriminating action rather than freezing a convenient interpretation as truth.

### Ambitious combinations and revisit conditions

These are coherent proposed configurations, not qualified implementations. They deserve full-configuration tests when their prerequisites exist. The first shallow learner does not become the permanent architecture by default.

| Candidate arrangement | How its parts could cooperate for the user | Prerequisites and a result that would reject this arrangement |
| --- | --- | --- |
| Relational episodic controller | Typed higher-order episodes preserve conditions; VSA or learned sparse recall finds partial-cue cases; bounded category management detects novelty; an applicability policy preserves exceptions before evidence selection | Grounded features/aliases, exact critical fields, collision/OOV and category-growth checks. Test category management separately before combining. Reject the tested arrangement if real extraction removes the gain, categories merge critical exceptions, or complete-task quality/cost loses to ordinary records and aliases. |
| Temporal and compiled controller | Observed event history and consequence-based distinctions guide a conditional default/exception policy; guarded plans reuse supported steps without forgetting the current goal | A stable event vocabulary, ordered outcomes and sufficient recurrence; measured compilation/invalidation cost. Reject if present-state rules match it, predicted phase causes consequential errors or stale guards/invalidation erase the advantage. Bayesian trees, DHTM and different compilers remain alternatives. |
| Joint adaptive controller | A bounded relational compatibility model jointly revises interpretations, conditional preferences, evidence obligations and bundles; compositional recall supplies candidates; reviewed outcomes update later versions | Supported variables/factors, bounded search or settling, observable intermediate contracts and independent outcome checks. Reject if internal agreement does not improve host usefulness, revisions oscillate, evidence becomes circular or updates damage retained exceptions. This may replace several logical boundaries as one declared composite. |

The meaning interface can also compare a grounded symbolic proposer, the current host's interpretation, or a separately qualified semantic model. A model-generated interpretation remains a hypothesis under exact scope and evidence checks. Neither the failed LFM routing configuration nor an unqualified encoder settles the entire semantic-model option. This design pass selects no additional model, invokes no host/model trial and assumes no free access, compatible runtime or token saving.

Use explicit status labels for deferred possibilities:

- **Untested compatible candidate:** the proposed contract can express it, but quality/cost are unknown. Examples include a grounded VSA recall adapter or bounded joint inference.
- **Deferred for data, cost or integration:** a named prerequisite is missing. Revisit ART when stable features/novelty errors and category limits exist; utility-equivalence when conditional outcomes are estimable; temporal models when history beats current state; circuits when repeated guarded inference is costly; online bandits when feedback/propensities and permitted action support exist.
- **Conditional specialised experiment:** resonators require a demonstrated compressed-factor decoding problem; energy settling requires bounded convergence/failure accounting; equilibrium-style learning requires a defined model and targets. These are not interchangeable with ordinary contrast retrieval.
- **Rejected claim or contract-incompatible use:** treating random codes as a semantic teacher, applying a unique-minimum stability theorem to multistable memory unchanged, treating coactivation as verified reward, rewriting explicit owner scope, bypassing identity checks or mixing repository facts into global preferences. Reject that claim/use, rather than the entire mechanism family.
- **Failed tested configuration:** preserve its exact conditions and receipts. The LFM and embedding results remain scoped evidence, not permanent prohibitions on every related arrangement.

For each revisit, name the surviving user-visible failure, the proposed information flow, the simpler comparator, the expected incremental benefit and the complete cost/maintenance risks before execution. If interactions are the hypothesis, compare a controlled pair of full configurations as well as the component ablation. Do not require each component to win alone when the proposed benefit is an interaction; do require the combination to beat an equally informed simpler arrangement. This gives ambitious combinations a fair test without adopting vocabulary or accumulating frameworks as evidence.

## Smallest discriminating experiment

Recommend **one bounded conditional-context experiment with a short diagnostic preflight**. Do not compare nine frameworks or train on the historical routing cases.

**Local hypothesis:** observed conditional task/personal state, learned as evidence requirements and checked against a real contrasting episode, improves decisive delivered evidence over a strong explicit-rule baseline at matched corpus, information and budget. The contrast component has a separate incremental-value test.

**Configuration hypothesis:** those improvements help the host preserve the intended meaning and larger project purpose, respect applicable preferences/exceptions, and produce a more useful permitted action or response. Evaluate this separately; local success can support another experiment without passing the configuration hypothesis. The shallow learner primarily tests the requirement-planning boundary, not the complete meaning interpreter.

### Diagnostic preflight

Use D02, D03, D06, D13, D18 and D23 as exposed diagnostic history, not new generalisation evidence. Capture the missing pre-cap stage trace. On the frozen fixture, separately substitute known-correct requirements, an included decisive candidate, correct preservation through assembly, and a correct final packet. Inspect correct personal-state substitution on suitable new conditional examples. Hold all other stages fixed and identify the first recovery point.

Give a pointer task its appropriate credit; leave D18 unavailable unless an eligible observation is explicitly supplied. A source lookup is not owner acceptance. Gold substitutions are diagnostic upper bounds, never the candidate controller's inputs or a claim of working semantics. Host-answer recovery requires a real host comparison; it cannot be inferred from packet inspection. None of these substitutions was executed in this review.

If correct requirements never change candidate/delivery outcomes and span/packing losses dominate, the highest-value first change is that bounded evidence path. Preserve the controller programme, but do not add a learner to hide an upstream or downstream defect.

### New conditional cases and comparisons

Propose **12 independent incident/task families with four situations each: 48 cases**. Use six families/24 cases for development and six families/24 cases as a frozen holdout, grouping all paraphrases, summaries and counterfactuals of one incident together. Split before tuning aliases, features, tree depth, examples or thresholds. Seek explicit owner-reviewed episodes; privacy-safe constructed counterfactuals may fill gaps but must be reported separately from naturally observed behaviour.

Cover phase-dependent evidence needs, durable preferences with narrow exceptions, a later correction to a familiar method, paraphrases, joint saved/applied/live evidence, missing discriminators and negative controls where history is irrelevant. Allow several independently valid investigation paths, while retaining exact critical exclusions. If 12 independent families or enough reviewed conditional labels are unavailable, report that data gap; do not manufacture independence from the old 24.

Each case also needs an owner-reviewed intent brief: intended goal/referents, larger-purpose information that must survive, conditional preference and exception, permissible scope, and acceptable useful responses/actions or a necessary clarification. Keep that evaluation brief separate from system inputs. A configuration that obtains the right files while pursuing the wrong deliverable fails the complete-case assessment. Constructed counterfactuals and third-party labels remain distinguishable from the owner's actual wording and judgement.

Use three main arms, with the same frozen corpus, source identities, observed fields, alias information, eligible case bank, acquisition limits and unchanged renderer:

| Arm | Intervention |
| --- | --- |
| A strong simple baseline | Existing retrieval plus a small explicit requirement-aware rule/case table and current exception precedence. Give this baseline the same observations and supporting cases; do not compare against a deliberately weak single-route classifier. |
| B learned conditional policy | Same typed inputs, but learn the shallow multi-output tree on development families. Retrieve a supported precedent; freeze policy and thresholds before holdout. |
| C policy plus contrast | Same frozen B policy and precedent, plus one contrast/discriminator check that can revise an obligation or trigger a permitted acquisition. Same total budgets as A/B. |

This isolates learned policy from explicit rules, and contrast from the learner. A typed-field oracle is a diagnostic arm, evaluated separately from the actual bounded extraction path. If the oracle works but real extraction fails, there is no deployable semantic gain. Audit whether optional aliases, reference requirements or held-out labels leaked into inputs. Prior statements legitimately available at query time can be inputs to every arm; concealed test labels cannot.

Keep this first bounded A/B/C study on one declared order, O1, to avoid confounding mechanism and schedule. Its configuration manifest records module versions, inputs, order/join points, policy/source/state identities, disabled options, limits and fallback. Every arm is evaluated as a complete arrangement, as well as through stage ablations. No order is thereby established as optimal.

The next ordering experiment, when initial recall/interpretation anchoring is a named uncertainty, is the controlled 2×2 study of explicit rules versus the selected learned policy under O1 versus O2, with contrast fixed identically. Seal independent cases before that comparison; exposed development traces can motivate it but cannot become new blind evidence. O3/O4 remain valid additional schedules with specific revision/latency questions. This design does not silently expand the first pilot into a sweep of all mechanisms and orders. A promising interaction can warrant a small matched pair of ambitious complete configurations through the same contracts, rather than an indefinitely growing sequence of isolated modules.

The initial test evaluates a frozen policy trained on reviewed examples. It does not establish continuous online learning. To test one reversible personal update within this same protocol, provide an explicit correction as an observed input to every arm, then compare their handling of a previously frozen follow-up. Keep this as a separately reported update probe, with no tuning on its outcome. A subsequent true online-learning claim would need a longer ordered evaluation.

**Integration and isolation:** run offline against an isolated source snapshot/case bank, with policy output in shadow mode. Production tools, settings and HeLa state stay unchanged. Log the requirement/candidate/bundle/delivery seam. Switching the experiment off restores arm A; policy versions and derived indexes are disposable. No new model, server or specialist library is necessary to test the first hypothesis. Training and inference on a tiny bounded tree should be modest; trustworthy labels and real feature extraction are the principal resource uncertainties, not proven cheap work.

### Measures and stopping rules

| Measure | Operational definition |
| --- | --- |
| Intent and larger purpose | Correct referents, current deliverable, retained project success condition and scope, judged against the separate intent brief. Include unfamiliar wording and cases where the correct response is a specific clarification. |
| Decisive delivered evidence | Fraction of reviewed mandatory facts/observations supported in the actual packet. Count pointer sufficiency according to the task; separately report candidate recall and body/span loss. |
| Conditional applicability | Correct preference/exception/phase use, including unknown and changed conditions; measure before and after the explicit correction probe. |
| Inappropriate inclusion | Irrelevant, misleading, stale or condition-inapplicable items and their bytes; report hard scope/currentness violations separately. |
| Correction and dependencies | Required pairs/groups preserved together, with current versions and source lineage; individual failures are visible. |
| False confidence and useful uncertainty | Unsupported closure of an unresolved obligation versus a specific disclosed gap that leads to a valid next check. Abstaining on everything cannot pass task quality. |
| Host and task outcome | Blinded paired host answers, source-grounded correctness, preference compliance, retained goal and useful permitted next action. Record executed outcomes separately from recommendations, plus avoidable owner restatements/follow-ups. Packet quality is an intermediate result. |
| Cost | Full request path: extraction, state access, candidate generation, inference, acquisitions, checks, assembly/rendering, protocol and follow-ups. Separately report cold start, preparation, labels/training, peak RSS, failed runs and host-answer latency. |

A useful **component advancement criterion**, precommitted before holdout, is at least three additional complete delivered-evidence successes across at least three held-out families for B or C over A, including a conditional reversal and a paraphrase; no new critical scope, identity, correction or decisive-fact regression. C earns its extra contrast step only if it improves B on at least two held-out contrasting cases from different families without a new consequential error. These are proposed decision rules for a small pilot, not statistical proof of general superiority.

For representative host validation, propose a balanced subset of 12 held-out tasks: six preselected before outcomes, plus six selected by a precommitted stage-disagreement rule, with equivalent fresh host context/model/tool transport and blinded scoring. Report this enriched sample separately from aggregate packet quality; it is not an unbiased estimate of production success. Until actual host comparisons occur, delivery gains remain provisional for the owner's finish line.

**Configuration advancement** additionally requires reviewed useful host outcomes with the correct goal and conditional scope. Record per-case wins/losses and their causes; a consequential new intent, goal-preservation or action error blocks adoption of that configuration despite a packet gain. If intent remains unproved, label the result as an evidence-planning improvement and advance to the meaning test rather than claim a personal controller. A recommendation in a read-only task is not evidence of successful execution, and a small enriched host sample does not establish ordinary owner acceptance.

Falsify or narrow the recommendation if correct conditional requirements do not help; B cannot beat explicit rules; contrasts add noise or suppress a valid interpretation; real feature extraction loses conditions/negation; required new evidence cannot survive assembly; or added cost exceeds the proposed benefit. If B helps but C does not, keep the learner and drop compulsory contrast. If A matches them, ship the simpler rule path after separate implementation approval. If candidate recall alone remains limiting after requirements are correct, compare one optional recall encoding against aliases/sparse features as a later experiment.

### Latency and hardware interpretation

The owner's approximately 2.5-second preferred path and occasional approximately 4.2-second quality path are **new proposed preferences**, not measured performance or changes to the failed LFM two-second gate. Project Antigravity config specifies a 30-second timeout ([.agents/mcp_config.json:18](../../.agents/mcp_config.json#L18)); generated Codex bindings also specify 30 seconds (`client_binding.py:158`). The effective current Codex host deadline was not independently verified. These layers do not establish a universal provider deadline. Respect whichever actual client/operation limit is tighter.

For this pilot, propose measuring against the 2.5-second preferred total and allowing a deeper path only for a named unresolved consequential distinction, up to the agreed approximately 4.2 seconds if the client permits it. Record every expansion and the deeper-path fraction; do not disguise repeated short calls as one fast result. No numeric production frequency is qualified by 24 holdout cases. Report the empirical maximum and small-sample limits rather than presenting noisy p95/p99 as a production tail guarantee. Index preparation, model start, offline training and extraction costs cannot disappear into background work.

The available experiments establish that some native/encoder/model paths execute on this older CPU and that a specific model/latency/quality configuration failed. They do not establish an inevitable hardware ceiling on conditional retrieval quality. The proposed tree does not inherently require AVX2 or the eGPU; actual responsiveness, memory and platform parity remain future measurements. A language change alone does not fix missing evidence, poor conditions or wrong spans.

## Progression toward the broader personal controller

Each phase has a finite question, observable output and an explicit advance, revise or stop decision. These are design gates, not execution authorisation or an automatic implementation queue. Independent work can proceed where dependencies permit; the gates prevent claiming a later capability from an earlier metric. Reuse qualified source/runtime evidence and open only the named uncertainty.

| Gate | Evidence needed and next architectural decision |
| --- | --- |
| Interface and loss visibility | Specify replaceable contracts, complete configuration identities, goal representation, read/write ownership, fixed constraints and revision triggers. Later validate adapters, disablement, drift and information preservation before comparing implementations. This document proposes the contracts; it does not implement or qualify them. |
| First conditional experiment | Run the bounded preflight and A/B/C study when authorised. Decide whether conditional evidence planning, contrasts or a narrower source/assembly repair earns the next step. Include representative intent and host outcomes now. A tree win is evidence about one planning mechanism, not the final controller architecture. |
| Grounded meaning and composition | Test personal references, novel paraphrases, conflicting familiar precedents and current exceptions against owner-reviewed intent briefs. Compare viable interpretation modules and the O1/O2 policy/order interaction on independent cases. A qualified semantic-model or joint proposer can enter through the same boundary; structured oracle state cannot stand in for actual grounding. |
| Sustained conditional adaptation | Use time-ordered correction/update sequences, delayed/missing feedback, preserved rare exceptions, explicit reversal and task-family transfer. Keep future labels unavailable at each decision. Distinguish a new owner instruction from inferred preference change. One update probe does not establish persistent learning or correct credit assignment. |
| Ambitious configuration comparison | When the surviving failure suggests an interaction, compare a coherent relational, temporal/compiled or joint arrangement against an equally informed simpler configuration. Use matched ablations to explain results, and whole-system outcomes to decide. Include all preparation, extraction, convergence/failure, maintenance and invalidation costs; do not assume composition is additive. |
| Host and ordinary-use integration | Establish real invocation, versioned state delivery, goal/usefulness preservation, understandable uncertainty and permitted action in representative ordinary use. Compare owner corrections/restatements and total effort over bounded tasks. Shadow packets, synthetic cases and source tests do not prove adoption, family usability or completion of T707/T708 and the wider personal build. |

The project vision and current success condition must survive the progression. At each gate, report what improved locally, whether complete host usefulness improved, what remains unknown and the one next discriminating decision. A failed mechanism can be replaced or recombined without abandoning the goal; repeated parameter or framework changes without new causal evidence do not count as progress. A finished experiment is a deliverable, not completion of the entire controller.

## Strongest counterargument and remaining unknowns

The strongest objection is that a controller adds a second fallible interpretation layer while current measurable errors include span selection, task-insensitive role ordering, unavailable observations and packing. A tiny labelled set can encode the researcher's assumptions rather than the owner's meaning. An attractive factorisation can still reinforce a wrong early hypothesis. If a few explicit predicates and span-aware acquisition recover the same held-out outcomes, the added learner is inferior in cost, auditability and maintenance.

Keep competing explanations visible when interpreting a result:

- If known-correct state helps but actual extraction does not, distinguish extraction error from oracle-label leakage or inconsistent intent labels before selecting a larger learner.
- If decisive candidates are present but absent from the final packet, selection, mandatory-group treatment and framing/packing are alternative causes. A recall improvement alone cannot establish the repair.
- If the packet supports the correct goal but the host acts unhelpfully, examine host use and action planning; do not automatically label every included memory harmful or increase retrieval.
- If the learner matches explicit rules, the baseline may already capture the available signal, or data/features may be inadequate. That result does not establish that personal adaptation is impossible; it does withhold evidence for adopting this learner.
- If a joint arrangement wins when its isolated components do not, test real interaction against hidden extra information, work or looser budgets. Equally, a poor linear ordering may conceal a useful mechanism. Compare matched configurations before rejecting or adopting the family.

The proposal remains worth a bounded test because source-only answers cannot establish prior intent, exceptions, applied settings and actual adoption together; and present associations do not learn those conditional evidence needs. The experiment should preserve that distinction rather than reducing the long-term ambition to a packet patch. Conversely, a component that improves internal inference while making the host misunderstand the owner is a configuration failure. Architectural judgement must consider both levels and allow a different mechanism or order when the evidence warrants it.

Still unknown: the quality/cost of real personal-state extraction; enough independent reviewed examples; reliable delayed credit; rare unseen exceptions; model-free handling of genuinely novel phrasing; stable usefulness across source revisions; native/host integration and actual host use; effective client deadlines; and complete cold/warm/tail cost. No new controller inference, training, causal substitution, host answer trial or broad suite ran in this review. Technical source checks, current binding observations and retained-result comparisons support the assessment; they do not close those gaps or the T707 umbrella.

## Return note for the research discussion

The live design supports this direction through scoped memory, correction handling, task-state fields, conversation continuity, source identity and safe delivery. What it lacks is learned conditional applicability and trustworthy outcome credit: HeLa learns lexical coactivation, frontier/Source Lens state is not automatically in native queries, and consumer acknowledgement is not owner usefulness.

Retained failures contradict a nine-module solution or a universal model/hardware explanation. Some correct files are already found; decisive spans, absent observations and packet selection fail at different stages. Zero excerpts and valid JSON are both inadequate quality measures.

The target remains adaptive personal meaning, conditional preferences/exceptions, retained project purpose, decisive evidence and useful host action. Test one typed situation view, a shallow multi-output evidence policy and optional contrasts first, while keeping the learner replaceable. Logical module contracts specify inputs/outputs, state ownership, version guards, information loss and failure behaviour; a joint mechanism may fulfil several roles through a composite contract.

Interpretation-first, recall-first, joined and bounded iterative schedules are valid candidates where inputs permit. Scope/access, evidence identity/corrections, actual delivery and after-feedback learning retain fixed dependencies. Keep the first 12-family/48-case A/B/C pilot on one order; a separate 2×2 policy/order comparison tests interactions without conflating them. Judge components locally and complete configurations by correct intent, preserved goal and useful action.

Relational/compositional, temporal/compiled and joint adaptive arrangements deserve controlled tests under stated data, grounding, cost and integration conditions. Deferred does not mean incompatible. Grounded novel wording, sustained correction learning, independent generalisation, host adoption and full-path cost remain unproved. This revision is a design proposal, with progression gates toward the complete controller and no production implementation or experiment execution.
