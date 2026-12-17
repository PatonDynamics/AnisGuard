"""Wave 2 regression tests: structural graph accuracy (AG-03/AG-04) and C++<->Python/warm-cold parity (AG-08)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import unified_learning  # noqa: E402
from anisguard.controller import (  # noqa: E402
    context_controller_circuit,
    context_controller_native,
)
from anisguard.core import exploratory_diffusion, repository_library  # noqa: E402

GEM_CORE = ROOT / "gem-core"


def test_ag03_static_ppr_resolves_python_submodules_and_large_cpp(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    (repo / "pkg" / "core").mkdir(parents=True)
    (repo / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    (repo / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "pkg" / "core" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "pkg" / "core" / "alpha.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "pkg" / "core" / "beta.py").write_text("VALUE = 2\n", encoding="utf-8")
    (repo / "pkg" / "core" / "caller.py").write_text(
        "from pkg.core import (\n"
        "    alpha,\n"
        "    beta,\n"
        ")\n"
        "from . import alpha as rel_alpha\n",
        encoding="utf-8",
    )
    (repo / "hdr.hpp").write_text("#pragma once\nint x();\n", encoding="utf-8")
    # Put #include past the old 64 KiB cap to prove bounded large C++ extraction works.
    (repo / "big.cpp").write_text(
        ("// padding line\n" * 5000) + '#include "hdr.hpp"\nint x(){return 1;}\n',
        encoding="utf-8",
    )

    res = repository_library.export_static_ppr_sidecar(str(repo))
    assert res["exported"] is True
    sidecar = (repo / ".agents" / "library" / "graph-ppr-v1.tsv").read_text(
        encoding="utf-8"
    )
    assert "provenance=static_imports" in sidecar.splitlines()[0]
    assert "pkg/core/caller.py\tpkg/core/alpha.py\timports\t" in sidecar
    assert "pkg/core/caller.py\tpkg/core/beta.py\timports\t" in sidecar
    assert "pkg/core/caller.py\tpkg/core/__init__.py\t" not in sidecar
    assert "big.cpp\thdr.hpp\timports\t" in sidecar

    meta = exploratory_diffusion.load_ast_graph_metadata(repo)
    assert meta["present"] is True
    assert meta["generation_match"] is True
    assert meta["provenance"] == "static_imports"


def test_ag04_generation_mismatch_rejected_by_python_and_cpp(tmp_path: Path) -> None:
    repo = tmp_path / "gen_repo"
    lib = repo / ".agents" / "library"
    lib.mkdir(parents=True)
    (repo / "a.py").write_text(
        "def alpha_unique_seed():\n    return 42\n", encoding="utf-8"
    )
    (repo / "b.py").write_text(
        "def companion_helper():\n    return 99\n", encoding="utf-8"
    )

    sidecar = lib / "graph-ppr-v1.tsv"
    stamp = lib / "graph-ppr-generation-v1.json"
    sidecar.write_text(
        "# anisguard-graph-ppr-v1\tgraph-gen-1\tprovenance=sourcelens_db\n"
        "a.py\tb.py\timports\t2.0\n",
        encoding="utf-8",
    )
    stamp.write_text(
        json.dumps({"schema_version": 1, "graph_id": "graph-gen-1"}) + "\n",
        encoding="utf-8",
    )

    adj_ok, _ = exploratory_diffusion.load_ast_graph_adjacency(repo)
    assert "a.py" in adj_ok and "b.py" in adj_ok
    assert (
        exploratory_diffusion.load_ast_graph_metadata(repo)["generation_match"] is True
    )

    # Simulate stale sidecar (generation stamp advanced to graph-gen-2 while TSV still says graph-gen-1)
    stamp.write_text(
        json.dumps({"schema_version": 1, "graph_id": "graph-gen-2"}) + "\n",
        encoding="utf-8",
    )
    meta_stale = exploratory_diffusion.load_ast_graph_metadata(repo)
    assert meta_stale["generation_match"] is False
    assert meta_stale["graph_id"] == "graph-gen-1"
    assert meta_stale["expected_graph_id"] == "graph-gen-2"
    adj_stale, _ = exploratory_diffusion.load_ast_graph_adjacency(repo)
    assert adj_stale == {}


def test_ag04_failed_publish_leaves_existing_ppr_sidecar_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "publish_repo"
    lib_dir = repo / ".agents" / "library"
    lib_dir.mkdir(parents=True)
    lib_dir.chmod(0o700)
    (repo / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    (repo / "mod_a.py").write_text("import mod_b\n", encoding="utf-8")
    (repo / "mod_b.py").write_text("X = 1\n", encoding="utf-8")
    sidecar = repo / ".agents" / "library" / "graph-ppr-v1.tsv"
    sentinel = (
        "# anisguard-graph-ppr-v1\tprior-gen\nmod_a.py\tmod_b.py\timports\t1.25\n"
    )
    sidecar.write_text(sentinel, encoding="utf-8")

    def _abort_publish(*_args, **_kwargs):
        raise repository_library.LibraryError("simulated publish abort", 409)

    monkeypatch.setattr(repository_library, "_publish_library_build", _abort_publish)
    preview = repository_library.preview_build(str(repo))
    with pytest.raises(
        repository_library.LibraryError, match="simulated publish abort"
    ):
        repository_library.apply_build(str(repo), preview, preview["preview_id"])
    # Sidecar must remain untouched when _publish_library_build fails.
    assert sidecar.read_text(encoding="utf-8") == sentinel


@pytest.mark.parametrize(
    ("prompt", "gear"),
    [
        ("before running tests check input", ""),
        ("Explain this", "question_or_audit"),
        ("Please help", "deep_build"),
        ("Please help", "surgical_fix"),
        ("before the migration", ""),
        ("before compaction save state", ""),
        ("before we changed the ranker", ""),
        ("before we switched to mmap", ""),
        ("investigate crash in server.py", "bug_investigation"),
        ("why did we pick this architecture", ""),
        ("run pytest on cold_archive.py", ""),
        ("thanks looks great", "pause_or_ack"),
    ],
)
def test_ag08_cpp_python_tier_circuit_cue_and_gear_parity(
    tmp_path: Path, prompt: str, gear: str
) -> None:
    assert GEM_CORE.is_file(), "gem-core must be built before parity test"
    repo = tmp_path / "circuit_repo"
    (repo / ".agents" / "working").mkdir(parents=True)
    row = {
        **context_controller_circuit.extract_tier_evidence(
            "fix server.py bug", "code_edit"
        ),
        **context_controller_circuit.classify_touched_paths_to_tiers(
            ["server.py"], "fix server.py bug"
        ),
    }
    snap = context_controller_circuit.compile_tier_routing_circuit(repo, [row])
    context_controller_circuit.save_tier_circuit(repo, snap, [row])

    py_ev = context_controller_circuit.extract_tier_evidence(prompt, gear=gear)
    cmd = [str(GEM_CORE), "eval-tier-circuit", str(repo), prompt]
    if gear:
        cmd.append(gear)
    env = {**os.environ, "ANISGUARD_OBSERVER_MODE": "1"}
    proc = subprocess.run(
        cmd, capture_output=True, text=True, timeout=15, env=env, check=False
    )
    assert proc.returncode == 0, proc.stderr
    cpp_payload = json.loads(proc.stdout)
    assert cpp_payload.get("loaded_from_disk") is True
    cpp_ev = cpp_payload.get("evidence") or {}
    assert cpp_ev == py_ev, f"C++/Python circuit drift for ({prompt!r}, {gear!r})"


def test_ag08_unicode_path_boost_json_parity_in_native_core(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert GEM_CORE.is_file()
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
    repo = tmp_path / "unicode_repo"
    (repo / "src").mkdir(parents=True)
    intl_rel = "src/café_модуль.py"
    plain_rel = "src/plain_worker.py"
    body = "def compute_signal_alpha(x):\n    return x * 2 + 1\n"
    (repo / intl_rel).write_text(body, encoding="utf-8")
    (repo / plain_rel).write_text(body, encoding="utf-8")

    # Persist helpful outcome via unified_learning (writes ASCII \uXXXX JSON escapes)
    for _ in range(4):
        unified_learning.record_feedback(
            repo,
            paths=[intl_rel],
            outcome="helpful",
            reason="unicode path boost parity test",
        )
    raw_ul = (repo / ".agents" / "working" / "unified-learning-v1.json").read_text(
        encoding="utf-8"
    )
    assert "\\u00e9" in raw_ul, "Expected Python json.dumps to escape non-ASCII path"

    # Build index and query via gem-core; boosted Unicode path must outrank identical plain file.
    idx_path = repo / ".agents" / "anisguard-antigravity-index.bin"
    env = {
        **os.environ,
        "ANISGUARD_REPO_ROOT": str(repo),
        "GEM_CORE_INDEX_PATH": str(idx_path),
        "ANISGUARD_HELA_MODE": "read_only",
        "ANISGUARD_GLOBAL_PDGD_DISABLE": "1",
    }
    env.pop("ANISGUARD_OBSERVER_MODE", None)
    env.pop("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", None)
    build_proc = subprocess.run(
        [str(GEM_CORE), "index", str(repo)],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
        check=False,
    )
    assert build_proc.returncode == 0, build_proc.stdout + build_proc.stderr

    req = (
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest", "version": "1"},
                },
            }
        )
        + "\n"
        + json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "compute_signal_alpha",
                        "tier": "source",
                        "retrieval_mode": "adaptive",
                    },
                },
            }
        )
        + "\n"
    )
    q_env = {**env, "ANISGUARD_OBSERVER_MODE": "1"}
    q_proc = subprocess.run(
        [str(GEM_CORE), "mcp", str(repo)],
        input=req,
        capture_output=True,
        text=True,
        timeout=30,
        env=q_env,
        check=False,
    )
    assert q_proc.returncode == 0, q_proc.stderr
    lines = [ln for ln in q_proc.stdout.splitlines() if ln.strip()]
    out_text = json.loads(lines[-1])["result"]["content"][0]["text"]
    pos_intl = out_text.find(intl_rel)
    pos_plain = out_text.find(plain_rel)
    assert pos_intl != -1 and pos_plain != -1
    assert pos_intl < pos_plain, (
        f"Unicode boosted path {intl_rel} should rank ahead of identical {plain_rel}"
    )


def test_ag08_hot_overlay_matches_clean_rebuild_after_edits_and_deletes(
    tmp_path: Path,
) -> None:
    assert GEM_CORE.is_file()
    repo = tmp_path / "overlay_repo"
    (repo / ".agents").mkdir(parents=True)
    for i in range(6):
        (repo / f"filler_{i}.py").write_text(
            f"def filler_{i}():\n    shared_metric_term = {i}\n    return shared_metric_term\n",
            encoding="utf-8",
        )
    (repo / "keep_target.py").write_text(
        "def evaluate_target():\n    shared_metric_term = 1\n    unique_anchor_omega = 2\n    return shared_metric_term + unique_anchor_omega\n",
        encoding="utf-8",
    )
    (repo / "obsolete_noise.py").write_text(
        "def old_noise():\n    shared_metric_term = 99\n    unique_anchor_omega = 99\n    deleted_ghost_token = 1\n",
        encoding="utf-8",
    )

    idx_overlay = repo / ".agents" / "overlay-index.bin"
    base_env = {
        **os.environ,
        "ANISGUARD_REPO_ROOT": str(repo),
        "ANISGUARD_HELA_MODE": "read_only",
        "ANISGUARD_GLOBAL_PDGD_DISABLE": "1",
        "ANISGUARD_FORCE_MMAP_SIDECAR": "1",
    }
    base_env.pop("ANISGUARD_OBSERVER_MODE", None)
    base_env.pop("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", None)
    p1 = subprocess.run(
        [str(GEM_CORE), "index", str(repo)],
        capture_output=True,
        text=True,
        timeout=30,
        env={**base_env, "GEM_CORE_INDEX_PATH": str(idx_overlay)},
        check=False,
    )
    assert p1.returncode == 0, p1.stdout + p1.stderr
    assert Path(f"{idx_overlay}.agbin").is_file()

    # Delete obsolete_noise.py and add fresh_winner.py so active N, avgdl, and DF all shift.
    (repo / "obsolete_noise.py").unlink()
    (repo / "fresh_winner.py").write_text(
        "def fresh_omega_handler():\n    unique_anchor_omega = 777\n    return unique_anchor_omega\n",
        encoding="utf-8",
    )

    def _mcp_query(index_file: Path, query_text: str) -> str:
        req = (
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "pytest", "version": "1"},
                    },
                }
            )
            + "\n"
            + json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "query_memory",
                        "arguments": {
                            "repo_scope": str(repo),
                            "query": query_text,
                            "tier": "source",
                            "retrieval_mode": "lexical",
                        },
                    },
                }
            )
            + "\n"
        )
        run_env = {
            **base_env,
            "ANISGUARD_OBSERVER_MODE": "1",
            "GEM_CORE_INDEX_PATH": str(index_file),
        }
        proc = subprocess.run(
            [str(GEM_CORE), "mcp", str(repo)],
            input=req,
            capture_output=True,
            text=True,
            timeout=30,
            env=run_env,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        resp = json.loads(lines[-1])
        return resp["result"]["content"][0]["text"]

    overlay_out = _mcp_query(idx_overlay, "unique_anchor_omega shared_metric_term")
    assert "obsolete_noise.py" not in overlay_out
    assert "fresh_winner.py" in overlay_out
    assert "keep_target.py" in overlay_out

    ghost_out = _mcp_query(idx_overlay, "deleted_ghost_token")
    assert "obsolete_noise.py" not in ghost_out

    idx_clean = repo / ".agents" / "clean-index.bin"
    p_clean = subprocess.run(
        [str(GEM_CORE), "index", str(repo)],
        capture_output=True,
        text=True,
        timeout=30,
        env={**base_env, "GEM_CORE_INDEX_PATH": str(idx_clean)},
        check=False,
    )
    assert p_clean.returncode == 0, p_clean.stdout + p_clean.stderr
    clean_out = _mcp_query(idx_clean, "unique_anchor_omega shared_metric_term")

    overlay_files = [
        ln for ln in overlay_out.splitlines() if ln.startswith("### Evidence:")
    ]
    clean_files = [
        ln for ln in clean_out.splitlines() if ln.startswith("### Evidence:")
    ]
    assert overlay_files == clean_files


def test_ag08_warm_native_retrieve_supports_adaptive_v3_ranking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert GEM_CORE.is_file()
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
    repo = tmp_path / "warm_v3_repo"
    (repo / ".agents" / "library").mkdir(parents=True)
    (repo / "OLD_AUDIT_NOTES.md").write_text(
        "# Archive Audit\narchive archive archive archive archive archive\n",
        encoding="utf-8",
    )
    (repo / "cold_archive.py").write_text(
        "def pack_cold_archive(items):\n    return len(items)\n",
        encoding="utf-8",
    )
    (repo / "turn_router.py").write_text(
        "import cold_archive\ndef route(items):\n    return cold_archive.pack_cold_archive(items)\n",
        encoding="utf-8",
    )
    (repo / ".agents" / "library" / "graph-ppr-v1.tsv").write_text(
        "# anisguard-graph-ppr-v1\twarm-test-gen\n"
        "turn_router.py\tcold_archive.py\timports\t1.5\n",
        encoding="utf-8",
    )

    with context_controller_native.NativeEvidence(
        GEM_CORE, repo, timeout=20.0
    ) as client:
        assert "adaptive_v3_retrieve_v1" in client.capabilities
        cands_v3 = client.retrieve(
            "cold_archive pack_cold_archive", tier="all", limit=6, adaptive_v3=True
        )
        assert cands_v3
        paths_v3 = [c["path"] for c in cands_v3]
        assert paths_v3[0] == "cold_archive.py"
        cands_legacy = client.retrieve(
            "cold_archive pack_cold_archive", tier="all", limit=6, adaptive_v3=False
        )
        assert cands_legacy
