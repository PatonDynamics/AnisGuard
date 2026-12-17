# AnisGuard communication guide

Use consistent state words and short structured briefs for newly written work.
Keep necessary detail, original source and conversations. This optional guide
clarifies existing evidence distinctions; it does not add permissions, a memory
tier, a language checker or always-loaded instructions. The live task state
remains in the canonical ledger.

The synthetic pilot retained 23 essential fields, including conflicting evidence
and superseded directions. Its 1,935 and 1,823 UTF-8 byte lengths are local text
measurements. Human comprehension and provider-token benefit were not measured.
These independent writing choices are STE-inspired; ASD-STE100 compliance and
a copy of its controlled dictionary are not claimed.

# Terms and evidence

Optional project guide, 12 October 2026. This small, STE-inspired glossary uses
consistent wording for new briefs and reports. It does not change product state,
permission, the original doctrine, source evidence, or stored conversations.

Use each state for a named artifact, process or client at a stated time and scope.
Attach evidence. These states are independent observations; they are not a ladder
that permits an agent to infer the later states from the earlier ones.

| Term | Meaning in this guide | Evidence needed for a claim |
|---|---|---|
| Proposed | A person or agent recommends a change. | Dated proposal and proposer. |
| Approved | The relevant authority permits a named action in a named scope. | Current authorization, exact target and conditions. Approval of an audit does not approve deployment. |
| Implemented | The intended change exists in the identified source or artifact. | Path, revision or hash, and explanation of the affected execution path. Report tests separately. |
| Built | The named build command produced an identified artifact. | Command result and artifact identity. |
| Configured | The identified configuration contains the intended value. | Scoped file or settings readback. It does not prove a consumer used the value. |
| Installed | The identified artifact was placed at the intended target. | Target identity, artifact hash and installation/readback receipt. |
| Process running | The intended executable was observed running. | Executable identity, process observation and timestamp. A process may use an older artifact. |
| Protocol responsive | The bound endpoint answered a named protocol request. | Endpoint/scope, request, response and timestamp. |
| Client loaded | The specified client session loaded the intended artifact or capability. | Client/version/session, artifact identity and client-side evidence. A server response alone is insufficient. |
| Accepted | The intended behavior met its stated completion condition in the intended environment. | Observed behavior, conditions and accepting authority. Separate technical validation from owner acceptance. |
| Saved | The intended value or record was persisted. | Persistence acknowledgement and readback. It does not prove application to a running consumer. |
| Applied | The intended consumer received the persisted change. | Consumer-specific apply result and readback; running and accepted remain separate. |
| Verified | A named check established a stated result under stated conditions. | Check, result and limits. Avoid an unqualified claim that the whole feature is verified. |
| Unknown | Required evidence is absent or inconclusive. | State the missing evidence and the next useful check. Unknown does not mean false. |
| Superseded | A later authoritative correction replaces a named earlier decision. | Both decision identifiers, their dates and the changed scope. Retain the earlier record as history. |

Use `yes`, `no`, `unknown`, or `not applicable` beside state fields when a brief
needs compact values. If an observation is old, state its time; do not silently
reuse it as a current claim. “No” needs contrary evidence. “Unknown” records an
evidence gap. Do not normalize proposed, approved, implemented or accepted into
“done.”

| Technical term | Meaning and boundary |
|---|---|
| Lexical retrieval | Retrieval using the query's words and indexed terms. In AnisGuard, the explicit lexical mode is the no-learning BM25 baseline; that describes the mode, not its quality. |
| BM25 | The term-based ranking method. Retain this technical name; report tokenization, scoring and caller behavior when those details matter. |
| Associative retrieval | AnisGuard's requested dual-path retrieval mode. It remains subject to the process HeLa mode; requesting it does not prove that learning or an additional path ran. |
| HeLa | The project's association/learning mechanism and process mode. Keep its name distinct from lexical ranking and from a generic claim of AI memory. |
| MCP | The protocol used by the scoped gateway. MCP health does not establish that an intended client loaded a tool. |
| Context budget | A specified limit on the material supplied to a consumer. Name the consumer, unit, accounting method and omitted material. Local packet size is not the actual host context. |
| Local UTF-8 bytes | The byte length of identified local text. It is reproducible for those exact bytes; it is not a provider token count. |
| Estimated tokens | A heuristic or tokenizer-based estimate with its method stated. It is not observed provider usage or a bill. |
| Provider usage | Usage counters supplied by the actual provider/host for the relevant task, including retries and delegated work when available. Mark missing counters explicitly. |
| Billing | Actual charges or billing records. Usage, cached input, local size and billing need separate evidence. |
| Evidence pointer | A locator for a claim's source, preferably with revision/hash, lines, date and omissions. It does not itself establish that the claim is true. |
| Alias | An additional search term attached to a defined concept. Retain original text and status distinctions; reviewed aliases are a proposed experiment, not an STE requirement. |

The repository contract already separates process, protocol and client evidence
([AGENTS.md](../AGENTS.md), AnisGuard MCP use). The current product
contract also separates Saved, Applied, Worker observed, Protocol checked, Client
loaded and Behavior accepted
([master source of truth](ANISGUARD_MASTER_SOURCE_OF_TRUTH.md),
around line 385). This draft gives those existing distinctions short definitions.
The native `query_memory` tool description identifies lexical as a no-learning
BM25 baseline and associative as a dual-path request constrained by process mode
([gem-core.cpp](../gem-core.cpp), line 7167 at the [pilot receipt's source hash](../.codex/recovery/20261012T-comparative-assessment/communication/COMMUNICATION_PILOT_RECEIPT.json)).

ASD's official overview says STE combines writing rules with a controlled
dictionary and permits subject-specific technical nouns and verbs under its
rules. It identifies Issue 9 as January 2025. These facts were verified from the
official indexed page on 12 October 2026; direct retrieval returned HTTP 403.
[ASD overview](https://www.asd-ste100.org/about_STE.html)

The wording and state definitions above are this project's independent proposal.
They are not a reproduction of the ASD dictionary or a claim of ASD-STE100
compliance. The official indexed tools page cautions that software aids require
human judgment and do not certify the text; direct retrieval also returned 403.
[ASD tools guidance](https://asd-ste100.org/STEsoftware.html)

# Brief and handoff template

Optional project guide, 12 October 2026. Apply this optional structure to new task briefs,
summary candidates and handoffs. Keep original evidence and conversations.
Populate the fields needed for the task; one short sentence is often enough.
Do not compress away a fact that would change the next action.

```text
Objective: [Owner's intended outcome and why it matters.]
Receiver and model: [Worker/client identity; selected model, or explicitly unknown.]
Scope: [Exact repository; permitted read/write targets. Identify unknown targets.]
Deliverable and completion: [Concrete result, accepting authority and conditions.]

Authority: [Current instruction/approval identifier and date; action it permits.]
Permissions: [Allowed operations; boundaries and conditions on further actions.]
Current decision: [Chosen approach and reason; alternatives when material.]
Supersession: [New correction replaces which earlier decision, for what scope.]

State: [For each relevant artifact/client: proposed, approved, implemented,
        installed, process running, protocol responsive, client loaded, accepted.
        Use yes/no/unknown/not applicable; attach times and evidence.]
Evidence: [Observed result -> source path/revision/hash/lines/time; omissions.]
Contradictions: [Conflicting observations; preserve both; useful separating check.]
Uncertainty: [Working assumption, hypothesis and missing evidence, kept distinct.]
Context and usage: [Budget/unit/consumer; omissions; measured local bytes;
                    provider counters or explicitly unknown.]

Already delivered: [Useful completed result and its evidence.]
Unfinished: [Remaining commitment; do not reactivate a superseded task.]
Next action: [Responsible worker, exact action, evidence needed and stop condition.]
Recovery: [Receipt/original/rollback pointer when the work changes state.]
```

For installation or recovery procedures, add a short ordered sequence. Each step
states its precondition, exact action, expected observation and what to do on
failure. Identify the exact artifact and target before a step that changes state.
Preserve the repository's existing preview, receipt and recovery requirements.

For a memory summary, keep the decision, reason, uncertainty, date, corrections
and source pointers. A draft summary is a candidate. A completed save needs the
enabled scoped memory tool's acknowledgement and readback; this template does
not perform or authorize that save. It does not rewrite any memory tier.

For a liaison handoff, add exact sender/receiver clients and repository scopes,
the selected model and its evidence, cancellation/result-delivery conditions and
the reviewer responsible for accepting the result. Preserve each client's
permissions. A clear handoff does not establish client loading or delivery.

Before sending, compare the result with its sources. Check that the objective,
hard boundaries, corrections, unresolved contradictions and next action remain
intact. If brevity conflicts with those fields, retain the fields.

Use direct verbs and stable technical names. Put a condition before its dependent
action. Keep source facts separate from an agent's interpretation. Avoid rigid
word limits when they would split a necessary dependency or hide a qualification.
These are independent project writing choices inspired by clear technical
writing; they are not a compliance test for ASD-STE100.

The [worked pilot](../.codex/recovery/20261012T-comparative-assessment/communication/COMMUNICATION_PILOT.md) shows one synthetic original and its
rewrite with a field-by-field preservation review. The
[glossary](#terms-and-evidence) defines the proposed state words.
