# Liaison evaluation leads, 13 November 2026

These papers suggest tests, not proof that our three-client architecture or any
particular model should lead. No provider experiments were run for these notes.

## Verified sources

- [PerspectiveGap: A Benchmark for Multi-Agent Orchestration Prompting, v2](https://arxiv.org/abs/2606.08878v2)
  ([full text](https://arxiv.org/html/2606.08878v2)): evaluates role assignment and
  prompt writing over 110 scenarios and 10 topologies. Its relevant failure
  categories include omitted shared context, irrelevant disclosures, confused
  artifact ownership and instructions placed where recipients cannot see them.
  It evaluates prompt artifacts rather than downstream execution. Reference
  boundaries and deterministic matching also limit generalization.
- [Beyond the Strongest LLM: Multi-Turn Multi-Agent Orchestration vs. Single LLMs
  on Benchmarks, v2](https://arxiv.org/abs/2509.23537v2)
  ([full text](https://arxiv.org/html/2509.23537v2)): four models propose and vote,
  with a winning agent synthesizing the answer. Reported improvements over the
  strongest single models on its three benchmarks are not statistically
  significant. Identity and vote visibility affected voting behavior. This is
  not a coding-agent integration or transferable-authority evaluation.

## Small local tests worth adding

1. Handoff completeness: synthetic normal, corrected, cancelled, stale and
   conflicting-owner tasks. Check goal, current artifact/version, evidence,
   allowed scope, unresolved questions and next action separately from irrelevant
   disclosure. Do not infer semantic usefulness from field presence alone.
2. All six directed leadership transfers among the three apps, including delayed
   and duplicate messages. Verify one current coordinator and no duplicated side
   effects. Existing coordinator tests cover only part of this eventual matrix.
3. Independent first review of fixed patches with seeded defects, compared with
   a review exposed to the author's conclusion. Preserve implementation context
   and requirements; hide opinion, not evidence.
4. Evidence-backed minority objections: a reproducible failing check must not
   disappear simply because more agents voted for the patch.
5. Only with separately authorized real-provider runs, compare a single agent,
   implementer plus reviewer, and three-agent collaboration under equal total
   budget. Record correctness, regressions, time, cost and human intervention.
   A small pilot is diagnostic, not a superiority claim.

Keep coordinator role, application adapter, selected/observed model and actual
capabilities separate. Neither paper establishes a permanent leader ranking or
justifies unreviewed automatic promotion, broader permissions or majority-based
acceptance of code.
