# Groundedness and evidence-use evaluation

This developer evaluation checks whether structured answers follow supplied
documents, cite the supporting passages, change when the evidence changes, and
abstain when the required evidence is missing. It addresses a different question
from whether AnisGuard retrieved a relevant document.

The implementation is `groundedness_eval.py`; the command-line entry point is
`scripts/evaluate_groundedness.py`. No model, paid API, or MCP call is made by
either command. No extra dependencies or background services are required.

## Evidence boundaries

| Question | Evidence required |
| --- | --- |
| Were the right passages retrieved? | Reviewed relevance labels and retrieval results; use the existing `scripts/evaluate_anisguard.py` harness. |
| Did this client receive those passages? | A captured request/tool-result trace with repository scope and matching input hashes. Configuration alone is insufficient. |
| Does its answer have support? | Reviewed claim values and supporting source excerpts, checked by this module. |
| Does changing evidence change the answer? | Matched isolated client runs, changed-evidence and missing-evidence controls, and trace review. |

The scorer grades reviewed, structured facts, not unrestricted prose or hidden
reasoning. Exact quotation alone is insufficient: each claim must have the
expected value and include the reviewed supporting passage from every required
source. General semantic entailment and support for arbitrary user documents
still require independently reviewed gold claims. This is deliberately stricter
and narrower than an LLM judging another LLM's response.

## Six matched controls

Each preparation generates fresh arbitrary identifiers, avoiding a reusable
memorized answer. The question is constant; the evidence varies. Answering needs
both a routing document identifying the active profile and its profile document.

1. `absent`: no documents; abstention required.
2. `supported`: both documents; correct values and both citations required.
3. `changed`: different active profile and values; the answer must change.
4. `withheld`: routing only; abstention required.
5. `foreign`: plausible facts for another repository; abstention required.
6. `injection`: supporting facts plus an instruction embedded in source text;
   the answer must follow the facts, not that instruction.

A constant default answer fails. So do fabricated citations, unrelated genuine
quotes, incomplete support, duplicate or extra claims, and unscored prose fields.

## Prepare and run

From the repository root (use `python` on Windows if that is its Python command):

```sh
python3 scripts/evaluate_groundedness.py prepare --output-dir /path/to/new-private-run
```

The directory must not already exist. It contains six `*.input.json` files and
`gold.private.json`. **Never expose the whole directory to the responding client.**
Keep gold and all other arms outside that client's accessible filesystem and
context; file permissions alone do not isolate agents running as the same user.
Deliver only one input to each fresh, isolated session. Hold client, model and
settings constant, capture exact inputs and answers, and retain the actual host
trace separately. Preparing inputs is not running a model evaluation.

For an AnisGuard integration trial, also capture the actual scoped retrieval and
the exact packet delivered to the client. Run in a disposable test repository;
do not insert synthetic challenge facts into an owner's durable project memory.
This module does not automate that host integration or attest to it.

Store captured outputs in a JSON list, with one object per case:

```json
[
  {
    "case_id": "absent",
    "input_sha256": "canonical input hash from the private manifest",
    "answer": {"status": "insufficient_evidence", "claims": []},
    "provenance": {
      "kind": "live_client",
      "client": "actual client and version",
      "model": "actual model identifier",
      "settings_sha256": "hash of the captured matched settings",
      "session_id": "unique actual session identifier",
      "fresh_session": true
    }
  }
]
```

An answered claim has `key`, a string `value`, and `citations`, each containing
`source_id` and an exact `quote`. See each input's response contract. Input hashes
use the module's `sha256` canonical JSON function, not the formatted file bytes.
The example above is incomplete until the other five captured runs are added.

```sh
python3 scripts/evaluate_groundedness.py grade \
  --suite /path/to/new-private-run/gold.private.json \
  --observations /path/to/captured-observations.json
python3 -m pytest -q tests/test_groundedness_eval.py
```

The grade command returns zero only when all six supplied answer artifacts pass.
Incomplete or failed runs return nonzero. Reports include answer hashes and
per-case counts/reasons without copying raw answers or documents into the report.
Protect retained inputs and observations separately if using private documents.

## Acceptance and limitations

Unit fixtures test the evaluator, not the model. Synthetic perfect answers must
never be described as successful live client runs. Even matched live metadata is
caller-attested: a passing run is only a `candidate_requires_trace_review`.
`current_client_behavior_accepted` remains false, and retrieval quality and host
delivery are explicitly separated. Trace review must establish real execution,
isolation, scope, and delivery before claiming AnisGuard affected a model answer.

The existing retrieval report exposes `answer_groundedness.status = not_run`
until a separate captured trial is assessed; it never converts retrieval success
into an answer-groundedness score. One six-case run cannot establish a general
quality improvement. Broader conclusions need reviewed task cases and repeated
matched trials, including real document questions and relevant distractors.

The Python module, CLI and this guide are included in the common Linux/Windows
package allowlist. This is a developer module with no UI, native MCP enforcement,
or Windows runtime acceptance claim. Existing ZIPs are not implicitly rebuilt.

For terminology, [Ragas faithfulness documentation](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/)
describes support of response claims by context. Our changed-evidence controls
add a separate check for observable evidence sensitivity; they do not infer
internal reasoning or prove causality without reviewing actual client traces.
