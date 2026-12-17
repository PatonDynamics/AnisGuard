"""Actual-native retrieval relevance and isolated learning/evaluation boundaries."""

from __future__ import annotations

import importlib.util
import json
import math
import re
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path

import pytest

_SHARED_SPEC = importlib.util.spec_from_file_location(
    "retrieval_quality_native_shared", Path(__file__).with_name("test_native_mcp.py")
)
_SHARED = importlib.util.module_from_spec(_SHARED_SPEC)
_SHARED_SPEC.loader.exec_module(_SHARED)
native_mcp_binary = _SHARED.native_mcp_binary


def _write(repo: Path, relative: str, text: str) -> Path:
    path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@contextmanager
def _native(binary: Path, repo: Path, tmp_path: Path, mode: str):
    process = _SHARED._start_bound_native_process(
        binary,
        repo,
        tmp_path / "home",
        tmp_path / "index.bin",
        hela_process_mode=mode,
    )
    try:
        yield process
    finally:
        process.stdin.close()
        process.terminate()
        process.wait(timeout=5)


def _call(process, repo: Path, name: str, **arguments):
    response = _SHARED._request(
        process,
        {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {
                "name": name,
                "arguments": {"repo_scope": str(repo), **arguments},
            },
        },
    )
    assert "error" not in response, response
    result = response["result"]
    assert not result.get("isError"), result
    return result["content"][0]["text"]


def _query(process, repo: Path, query: str, mode: str = "lexical") -> str:
    return _call(
        process,
        repo,
        "query_memory",
        query=query,
        tier="source",
        retrieval_mode=mode,
        response_mode="full",
    )


def _evidence(packet: str) -> tuple[tuple[str, str], ...]:
    """Compare delivered evidence across processes without session diagnostics."""
    return tuple(
        re.findall(r"(### Evidence: [^\n]+)\n```\n(.*?)```", packet, re.DOTALL)
    )


def _paths(packet: str) -> list[str]:
    return re.findall(r"### Evidence: `([^`]+)`", packet)


def _diagnostics(packet: str):
    evidence = _evidence(packet)
    assert evidence, packet
    number = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
    parsed = []
    for header, _ in evidence:
        diagnostics = re.search(
            rf"; selection priority (\d+); lexical score ({number})"
            rf"; association contribution ({number}); ranking score ({number})",
            header,
        )
        assert diagnostics is not None, header
        priority = int(diagnostics[1])
        lexical, association, ranking = map(float, diagnostics.group(2, 3, 4))
        assert priority >= 0
        assert all(math.isfinite(value) for value in (lexical, association, ranking))
        assert lexical >= 0 and association >= 0
        parsed.append((header, priority, lexical, association, ranking))
    return parsed


def _assert_lexical_diagnostics(packet: str) -> None:
    for _, _, lexical, association, _ in _diagnostics(packet):
        assert lexical > 0
        assert association == 0, "Lexical-only retrieval used associations"


@pytest.fixture
def relevance_repo(tmp_path):
    repo = tmp_path / "business-repo"
    _write(repo, ".agents/shield_config.json", '{"workflow_depth":70}\n')
    _write(
        repo,
        "docs/REFUND_POLICY.md",
        "# Customer refund policy\n"
        "Customers qualify for refunds after delivery only when damaged goods "
        "are reported within seven days. Buyers receive money back for damaged "
        "delivered orders after the support team approves their evidence.\n",
    )
    _write(
        repo,
        "refund_runtime.py",
        "def refund_eligibility(order):\n"
        "    # This Python function calculates refund eligibility.\n"
        "    return order.damage_report_days <= 7\n" + "# refunds orders\n" * 35,
    )
    _write(
        repo,
        ".agents/working/refund_probe.py",
        "def diagnostic_probe():\n    return None\n" + "# refunds orders\n" * 45,
    )
    _write(
        repo,
        ".agents/skills/finance-demo/examples/refund_example.py",
        "def tutorial_example():\n    return None\n" + "# refunds orders\n" * 45,
    )
    _write(
        repo,
        ".agents/working/runtime_report.md",
        "# Generated diagnostic report\nDiagnostic worker is idle.\n",
    )
    _write(
        repo,
        ".gitignore",
        "refund_runtime.py\n.agents/working/\n.agents/skills/\n",
    )
    return repo


@pytest.mark.parametrize(
    "query",
    [
        "What conditions qualify customer refunds after delivery?",
        "Can buyers receive money back for damaged delivered orders?",
        "What is the source of truth for customer refund policy?",
        "Which method handles damaged delivered orders?",
    ],
)
def test_business_answers_outrank_incidental_repetitive_code(
    native_mcp_binary, tmp_path, relevance_repo, query
):
    with _native(native_mcp_binary, relevance_repo, tmp_path, "read_only") as process:
        packet = _query(process, relevance_repo, query)
    paths = _paths(packet)
    answer = str(relevance_repo / "docs/REFUND_POLICY.md")
    assert paths, packet
    assert paths[0] == answer, (
        "The answer-bearing business policy must precede weak code matches; "
        f"delivered order was {paths}"
    )
    assert "seven days" in packet
    _assert_lexical_diagnostics(packet)


def test_clear_implementation_question_still_prioritizes_product_code(
    native_mcp_binary, tmp_path, relevance_repo
):
    with _native(native_mcp_binary, relevance_repo, tmp_path, "read_only") as process:
        packet = _query(
            process,
            relevance_repo,
            "Which Python function calculates refund eligibility?",
        )
    assert _paths(packet)[0] == str(relevance_repo / "refund_runtime.py"), packet
    assert "document role implementation_source" in packet
    assert "def refund_eligibility" in packet
    _assert_lexical_diagnostics(packet)


@pytest.mark.parametrize(
    ("relative", "role", "content"),
    [
        (".agents/working/refund_probe.py", "supporting_source", "diagnostic_probe"),
        (
            ".agents/skills/finance-demo/examples/refund_example.py",
            "external_material",
            "tutorial_example",
        ),
        (
            ".agents/working/runtime_report.md",
            "generated_view",
            "Diagnostic worker is idle",
        ),
    ],
)
def test_explicit_supporting_and_example_paths_remain_navigable(
    native_mcp_binary, tmp_path, relevance_repo, relative, role, content
):
    with _native(native_mcp_binary, relevance_repo, tmp_path, "read_only") as process:
        packet = _query(process, relevance_repo, relative)
    assert _paths(packet) == [str(relevance_repo / relative)], packet
    assert f"document role {role}" in packet
    assert content in packet


@pytest.mark.parametrize("ancestor", [".agents/working", ".agents/skills"])
def test_managed_roles_are_relative_to_the_bound_repository(
    native_mcp_binary, tmp_path, relevance_repo, ancestor
):
    repo = tmp_path / ancestor / "business-repo"
    shutil.copytree(relevance_repo, repo)
    with _native(native_mcp_binary, repo, tmp_path, "read_only") as process:
        business = _query(
            process, repo, "What conditions qualify customer refunds after delivery?"
        )
        implementation = _query(process, repo, "refund_runtime.py")
        policy = _query(process, repo, "docs/REFUND_POLICY.md")
    assert _paths(business)[0] == str(repo / "docs/REFUND_POLICY.md"), business
    assert _paths(implementation) == [str(repo / "refund_runtime.py")]
    assert "document role implementation_source" in implementation
    assert _paths(policy) == [str(repo / "docs/REFUND_POLICY.md")]
    assert "document role reference" in policy


def test_imported_evidence_reports_its_real_zero_lexical_score(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "import-repo"
    _write(repo, ".agents/shield_config.json", '{"workflow_depth":70}\n')
    _write(repo, "adapter.py", "# quartz beacon\nimport helper\n")
    helper = _write(repo, "helper.py", "def glacier():\n    return 7\n")
    with _native(native_mcp_binary, repo, tmp_path, "read_only") as process:
        packet = _query(process, repo, "quartz beacon")
    assert str(helper) in _paths(packet), packet
    imported = [
        item
        for item in _diagnostics(packet)
        if item[0].startswith(f"### Evidence: `{helper}`")
    ]
    assert len(imported) == 1, packet
    header, _, lexical, association, ranking = imported[0]
    assert "retrieval path dependency-reference" in header
    assert lexical == 0, "An import ranking floor was reported as a lexical match"
    assert association == 0
    assert ranking > 0, "The dependency ranking floor was lost"


def test_frozen_learning_evaluation_survives_restart_without_training_on_queries(
    native_mcp_binary, tmp_path
):
    """Synthetic association capability proof, without a real-task benefit claim."""
    repo = tmp_path / "learning-repo"
    _write(repo, ".agents/shield_config.json", '{"workflow_depth":70}\n')
    for name in ("core_memory.md", "episodic_memory.md", "archival_memory.md"):
        _write(repo, f".agents/memory/{name}", f"# {name}\n")
    _write(
        repo,
        "cue.py",
        "def orion_destination_resolver():\n    return 'bridge calibration target'\n",
    )
    _write(
        repo,
        "associated.py",
        "def hidden_route():\n    return 'bridge calibration hidden evidence'\n",
    )
    _write(
        repo,
        "associated_b.py",
        "def alternate_route():\n    return 'bridge calibration secondary evidence'\n",
    )
    protected = {path: path.read_bytes() for path in repo.rglob("*") if path.is_file()}
    state_path = repo / ".agents/anisguard-hela-state-v2.txt"
    evaluation_queries = ("orion destination", "Where is the orion resolver?")

    # Evaluate an untrained baseline with both retrieval modes, never learning.
    baseline_paths = {}
    with _native(native_mcp_binary, repo, tmp_path, "read_only") as process:
        for query in evaluation_queries:
            for mode in ("lexical", "associative"):
                packet = _query(process, repo, query, mode)
                assert "cue.py" in packet
                assert "process=read_only" in packet
                baseline_paths[query, mode] = set(_paths(packet))
        assert not state_path.exists()
        baseline = json.loads(_call(process, repo, "get_memory_status"))[
            "association_memory"
        ]
        assert baseline["retrievals"] == 0

    # Training is a separate process and query set; held-out wording is never trained.
    with _native(native_mcp_binary, repo, tmp_path, "learn") as process:
        for _ in range(6):
            packet = _query(process, repo, "bridge calibration", "associative")
            assert "associated.py" in packet
        trained = json.loads(_call(process, repo, "get_memory_status"))[
            "association_memory"
        ]
    assert state_path.is_file()
    frozen_state = state_path.read_bytes()
    assert trained["retrievals"] == 6
    assert trained["nodes"] >= 2 and trained["edges"] >= 1
    assert b"Where is the orion resolver?" not in frozen_state

    # The shared calibration words make these neighbors relevant in this synthetic
    # corpus. This demonstrates the associative path, not production usefulness.
    neighbors = {str(repo / "associated.py"), str(repo / "associated_b.py")}
    cue_query = evaluation_queries[0]
    assert not neighbors & baseline_paths[cue_query, "lexical"]
    assert not neighbors & baseline_paths[cue_query, "associative"]

    # Two fresh consumers must deliver stable evidence and leave learned state frozen.
    results = []
    for _ in range(2):
        with _native(native_mcp_binary, repo, tmp_path, "read_only") as process:
            delivered = {}
            delivered_paths = {}
            for query in evaluation_queries:
                for mode in ("lexical", "associative"):
                    packet = _query(process, repo, query, mode)
                    assert "process=read_only" in packet
                    assert "learning=disabled" in packet
                    delivered[query, mode] = _evidence(packet)
                    delivered_paths[query, mode] = set(_paths(packet))
                    assert delivered[query, mode], packet
            assert not neighbors & delivered_paths[cue_query, "lexical"]
            assert neighbors & delivered_paths[cue_query, "associative"], (
                "Frozen associative retrieval did not deliver a trained neighbor"
            )
            frozen = json.loads(_call(process, repo, "get_memory_status"))[
                "association_memory"
            ]
            assert {key: frozen[key] for key in ("retrievals", "nodes", "edges")} == {
                key: trained[key] for key in ("retrievals", "nodes", "edges")
            }
            assert state_path.read_bytes() == frozen_state
            results.append(delivered)
    assert results[0] == results[1]
    assert {path: path.read_bytes() for path in protected} == protected


def test_learning_delivers_nonoverlapping_runbook_evidence_after_restart(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "runbook-repo"
    _write(repo, ".agents/shield_config.json", '{"workflow_depth":70}\n')
    cue = _write(
        repo,
        "docs/CUE.md",
        "# Orion resolver\nOrion resolver is a handoff procedure, bridge calibration.\n",
    )
    overview = "Orion resolver is referenced in this index."
    procedure = "Bridge calibration requires draining the prior lease and waiting seven seconds."
    runbook = _write(
        repo,
        "docs/RUNBOOK.md",
        f"# Overview\n{overview}\n\n## Recovery restraint\n{procedure}\n",
    )
    unrelated = _write(
        repo, "docs/OTHER.md", "# Nimbus\nNimbus handles invoice routing.\n"
    )
    graph = repo / ".agents/anisguard-hela-state-v2.txt"
    held_out = (
        "Locate orion resolver",
        "How should an Orion resolver handoff proceed?",
    )
    untrained = {}
    with _native(native_mcp_binary, repo, tmp_path, "read_only") as process:
        for query in held_out:
            packet = _query(process, repo, query, "associative")
            assert overview in packet and procedure not in packet
            assert str(cue) in _paths(packet)
            assert str(runbook) in _paths(packet)
            untrained[query] = _evidence(packet)
        unrelated_control = _evidence(
            _query(process, repo, "Nimbus invoice", "associative")
        )
        assert any(str(unrelated) in header for header, _ in unrelated_control)
    assert not graph.exists()

    with _native(native_mcp_binary, repo, tmp_path, "learn") as process:
        for _ in range(3):
            training = _query(process, repo, "bridge calibration", "associative")
            assert "learning=persisted" in training
    frozen = graph.read_bytes()

    with _native(native_mcp_binary, repo, tmp_path, "read_only") as process:
        for query in held_out:
            lexical = _query(process, repo, query, "lexical")
            assert _evidence(lexical) == untrained[query]
            trained = _query(process, repo, query, "associative")
            evidence = _evidence(trained)
            learned = [(header, body) for header, body in evidence if procedure in body]
            assert len(learned) == 1, trained
            header, body = learned[0]
            assert f"`{runbook}` (around line 4;" in header
            assert "retrieval path associative" in header and "activated by" in header
            assert f"5 | {procedure}" in body
            assert (
                tuple(item for item in evidence if item not in learned)
                == untrained[query]
            )
        assert (
            _evidence(_query(process, repo, "Nimbus invoice", "associative"))
            == unrelated_control
        )
        assert procedure not in _query(
            process, repo, "Open docs/RUNBOOK.md:2", "associative"
        )
        assert procedure not in _query(
            process, repo, "orion resolver in docs/RUNBOOK.md", "associative"
        )
    assert graph.read_bytes() == frozen


def test_unmatched_query_does_not_report_heLa_learning_or_write_state(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "unmatched-repo"
    _write(repo, ".agents/shield_config.json", '{"workflow_depth":70}\n')
    _write(repo, "docs/CUE.md", "# Orion\nBridge calibration can resume.\n")
    graph = repo / ".agents/anisguard-hela-state-v2.txt"
    with _native(native_mcp_binary, repo, tmp_path, "learn") as process:
        unmatched = _query(process, repo, "quuxadecimal zonkify", "associative")
        assert "learning=not_persisted; reason=no_lexical_matches" in unmatched
        assert not graph.exists()
        assert "learning=persisted" in _query(
            process, repo, "bridge calibration", "associative"
        )
        frozen = graph.read_bytes()
        unmatched = _query(process, repo, "quuxadecimal zonkify", "associative")
        assert "learning=not_persisted; reason=no_lexical_matches" in unmatched
        assert graph.read_bytes() == frozen


def test_learning_rechecks_source_overlap_when_the_cached_chunk_was_shortened(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "overlap-repo"
    _write(repo, ".agents/shield_config.json", '{"workflow_depth":70}\n')
    _write(
        repo,
        "docs/CUE.md",
        "# Orion resolver\nOrion resolver uses bridge calibration.\n",
    )
    first_line = "# Orion resolver overview"
    procedure = "Bridge calibration requires draining the prior lease."
    runbook = _write(
        repo,
        "runbook.py",
        first_line + "\n" + "# spacer\n" * 49 + f"# {procedure}\n" + "# spacer\n" * 14,
    )
    graph = repo / ".agents/anisguard-hela-state-v2.txt"
    with _native(native_mcp_binary, repo, tmp_path, "learn") as process:
        for _ in range(3):
            assert "learning=persisted" in _query(
                process, repo, "bridge calibration", "associative"
            )
    frozen = graph.read_bytes()

    # Code windows overlap. Give the first cached window a misleadingly short
    # body while leaving ranking tokens, the source, and its manifest intact.
    cache = tmp_path / "index.bin"
    serialized = cache.read_text(encoding="utf-8").splitlines(keepends=True)
    anchor = ["[CHUNK]\n", f"{runbook}\n", "1\n"]
    starts = [i for i in range(len(serialized)) if serialized[i : i + 3] == anchor]
    assert len(starts) == 1
    offset = starts[0] + 5
    assert serialized[offset] == "[CONTENT_V2]\n"
    assert "# spacer" in serialized[offset + 1]
    serialized[offset + 1] = first_line + "\\n\n"
    cache.write_text("".join(serialized), encoding="utf-8")

    with _native(native_mcp_binary, repo, tmp_path, "read_only") as process:
        packet = _query(process, repo, "Locate orion resolver", "associative")
    assert _paths(packet).count(str(runbook)) == 1, packet
    assert first_line in packet and procedure not in packet
    assert graph.read_bytes() == frozen


def test_compact_escape_overflow_keeps_direct_excerpts(native_mcp_binary):
    # Keep the path overhead reproducible so the optional excerpt fits the raw
    # budget and only its escaped JSON pushes the packet over the outer limit.
    with tempfile.TemporaryDirectory(prefix="anisguard-compact-") as directory:
        root = Path(directory)
        repo = root / "overlap-compact-repo"
        _write(
            repo,
            ".agents/shield_config.json",
            '{"workflow_depth":70,"context_limit_percent":20}\n',
        )
        _write(
            repo,
            "docs/CUE.md",
            "# Orion resolver\nOrion resolver is a handoff procedure, bridge calibration.\n",
        )
        markers = [f"DIRECT_MARKER_{i:02d}" for i in range(19)]
        direct = "".join(
            f"Orion resolver {marker} " + "a" * 545 + '"' * 45 + "\n"
            for marker in markers
        )
        procedure = "Bridge calibration requires draining the prior lease and waiting seven seconds."
        _write(
            repo,
            "docs/RUNBOOK.md",
            f"# Overview\n{direct}\n## Recovery restraint\n{procedure}\n"
            + '"' * 1000
            + "\n",
        )

        def compact(process):
            raw = _call(
                process,
                repo,
                "query_memory",
                query="Locate orion resolver",
                tier="source",
                retrieval_mode="associative",
                response_mode="compact",
            )
            assert len(raw.encode()) <= 16896
            return json.loads(raw)

        with _native(native_mcp_binary, repo, root, "read_only") as process:
            baseline = compact(process)
        assert all(marker in baseline["packet"] for marker in markers)

        with _native(native_mcp_binary, repo, root, "learn") as process:
            for _ in range(3):
                assert "learning=persisted" in _query(
                    process, repo, "bridge calibration", "associative"
                )
        graph = repo / ".agents/anisguard-hela-state-v2.txt"
        frozen = graph.read_bytes()

        with _native(native_mcp_binary, repo, root, "read_only") as process:
            trained = compact(process)
        assert all(marker in trained["packet"] for marker in markers)
        assert trained == baseline
        assert graph.read_bytes() == frozen


@pytest.mark.parametrize(
    ("subject", "training", "held_out", "answer"),
    [
        (
            "Antigravity startup",
            "artifact profile",
            ("Antigravity startup routing", "How is Antigravity startup routed?"),
            "Use the first explicit user input from "
            "the matching conversation directory.",
        ),
        (
            "Liaison continuation",
            "reservation review",
            ("Liaison continuation criteria", "What gates Liaison continuation?"),
            "Accept the exact completed result before "
            "releasing the next prepared worker.",
        ),
        (
            "Source Lens reuse",
            "export provenance",
            ("Source Lens reuse conditions", "What governs Source Lens reuse?"),
            "Require a license record for the selected module "
            "and identify the input artifact.",
        ),
    ],
)
def test_frozen_held_out_task_ranks_and_recall(
    native_mcp_binary, tmp_path, subject, training, held_out, answer
):
    """Measure answer-bearing chunks, with lexical and unrelated negative controls."""
    repo = tmp_path / "workspace-fixture"
    _write(repo, ".agents/shield_config.json", '{"workflow_depth":70}\n')
    _write(repo, "docs/START.md", f"# {subject}\nConsult the {training} procedure.\n")
    overview = "The reference index lists this runbook."
    runbook = _write(
        repo,
        "docs/RUNBOOK.md",
        f"# Overview\n{overview}\n\n## Procedure\n"
        f"The {training} procedure applies. {answer}\n",
    )
    _write(
        repo, "docs/CONTROL.md", "# Quarterly irrigation\nCheck the pump pressure.\n"
    )
    graph = repo / ".agents/anisguard-hela-state-v2.txt"
    index = tmp_path / "index.bin"
    sources = {path: path.read_bytes() for path in repo.rglob("*") if path.is_file()}

    def read_packet(process, query, mode="associative"):
        packet = _query(process, repo, query, mode)
        assert "process=read_only" in packet and "learning=disabled" in packet
        return _evidence(packet)

    def answer_rank(evidence):
        return next(
            (
                rank
                for rank, (header, body) in enumerate(evidence, 1)
                if str(runbook) in header and answer in body
            ),
            None,
        )

    with _native(native_mcp_binary, repo, tmp_path, "read_only") as process:
        baselines = [read_packet(process, query) for query in held_out]
        lexical = [read_packet(process, query, "lexical") for query in held_out]
        unrelated = read_packet(process, "Quarterly irrigation")
    assert not graph.exists()
    frozen_index = index.read_bytes()
    assert baselines == lexical
    assert [answer_rank(value) for value in baselines] == [None, None]

    with _native(native_mcp_binary, repo, tmp_path, "learn") as process:
        for _ in range(3):
            assert "learning=persisted" in _query(
                process, repo, training, "associative"
            )
    frozen_graph = graph.read_bytes()
    assert index.read_bytes() == frozen_index

    with _native(native_mcp_binary, repo, tmp_path, "read_only") as process:
        after = [read_packet(process, query) for query in held_out]
        assert [read_packet(process, query, "lexical") for query in held_out] == lexical
        assert read_packet(process, "Quarterly irrigation") == unrelated
    ranks = [answer_rank(value) for value in after]
    assert all(rank is not None and rank <= 3 for rank in ranks), json.dumps(after)
    assert index.read_bytes() == frozen_index and graph.read_bytes() == frozen_graph
    assert all(path.read_bytes() == content for path, content in sources.items())
    print(
        json.dumps(
            {
                "task": subject,
                "queries": len(held_out),
                "untrained_ranks": [None, None],
                "trained_ranks": ranks,
                "answer_recall_at_3": {"untrained": 0.0, "trained": 1.0},
                "mrr": {
                    "untrained": 0.0,
                    "trained": sum(1 / rank for rank in ranks) / len(ranks),
                },
            }
        )
    )
