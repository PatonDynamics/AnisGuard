"""Offline contract tests for Stage 1 external & prequential benchmark runners."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import _bench_common  # noqa: E402
import eval_cosqa_semantic  # noqa: E402
import eval_longmemeval_official  # noqa: E402
import eval_online_learning_prequential  # noqa: E402
import eval_swebench_localization  # noqa: E402


def test_bench_common_ir_metrics_and_bootstrap_stats() -> None:
    m = _bench_common.compute_ir_metrics(
        ["a.py", "b.py", "c.py", "d.py", "e.py"],
        {"b.py", "d.py"},
    )
    assert m["mrr"] == 0.5
    assert m["recall1"] == 0.0
    assert m["recall5"] == 1.0
    assert m["exact5"] == 1.0
    assert 0.5 < m["ndcg5"] < 1.0

    base = [0.2] * 25
    cand = [0.6] * 25
    ci = _bench_common.paired_bootstrap_ci(base, cand, resamples=400)
    assert ci["delta"] == 0.4
    assert ci["ci_lo"] > 0.0
    assert ci["p_bootstrap"] < 0.05
    assert _bench_common.wilcoxon_signed_rank_p(base, cand) < 0.05


def test_swebench_patch_parser_and_stratified_selector() -> None:
    patch = (
        "diff --git a/flask/app.py b/flask/app.py\n"
        "--- a/flask/app.py\n"
        "+++ b/flask/app.py\n"
        "@@ -1,2 +1,2 @@\n"
        "diff --git a/flask/blueprints.py b/flask/blueprints.py\n"
        "--- a/flask/blueprints.py\n"
        "+++ b/flask/blueprints.py\n"
    )
    assert eval_swebench_localization.extract_gold_patch_files(patch) == {
        "flask/app.py",
        "flask/blueprints.py",
    }
    rows = [{"repo": f"org/r{i % 3}", "instance_id": f"id-{i}"} for i in range(30)]
    sub = eval_swebench_localization.select_swebench_subset(rows, mode="9")
    assert len(sub) == 9
    assert len({r["repo"] for r in sub}) == 3


def test_prequential_query_masking_hides_paths_and_stems() -> None:
    masked = eval_online_learning_prequential.mask_commit_query(
        "Fix cold_archive.py locking and turn_router fallback in abc1234",
        ["cold_archive.py", "anisguard/core/turn_router.py"],
    )
    assert "cold_archive" not in masked.lower()
    assert "turn_router" not in masked.lower()
    assert "abc1234" not in masked
    assert "locking" in masked.lower()


def test_longmemeval_workspace_materialization_uses_real_cold_iceberg(
    tmp_path: Path,
) -> None:
    item = {
        "question_id": "q1",
        "question_type": "temporal-reasoning",
        "question": "Which port replaced 8111?",
        "answer_session_ids": ["s_old", "s_new"],
        "haystack_session_ids": ["s_old", "s_mid", "s_new", "s_tail"],
        "haystack_dates": [
            "2025/01/01 (Wed) 10:00",
            "2025/02/01 (Sat) 10:00",
            "2025/03/01 (Sat) 10:00",
            "2025/04/01 (Tue) 10:00",
        ],
        "haystack_sessions": [
            [{"role": "user", "content": "Early port was 8111 " + ("x" * 1200)}],
            [{"role": "user", "content": "Middle notes about UI " + ("y" * 1200)}],
            [{"role": "user", "content": "Switched to ActivePort 9443."}],
            [{"role": "user", "content": "Unrelated chatter."}],
        ],
    }
    hot, cold = eval_longmemeval_official._materialize_longmem_workspace(
        tmp_path, item, iceberg_ratio=0.5
    )
    assert hot == 2
    assert cold == 2
    assert (tmp_path / ".agents" / "memory" / "cold_archive.jsonl.zst").is_file()
    ranked = eval_longmemeval_official._extract_ranked_sessions(
        "### Session [SESS:s_new]\n",
        [{"heading": "### Session [SESS:s_old]", "text": "Early port"}],
    )
    assert set(ranked) == {"s_new", "s_old"}


def test_cosqa_low_lexical_overlap_detector() -> None:
    assert eval_cosqa_semantic._is_low_lexical_overlap(
        "how to flatten nested arrays in python",
        "def chain_iter(items): return [x for sub in items for x in sub]",
    )
    assert not eval_cosqa_semantic._is_low_lexical_overlap(
        "parse json string safely",
        "def parse_json_string(payload): return json.loads(payload)",
    )
