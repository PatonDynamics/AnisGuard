from pathlib import Path

from anisguard.platform.context_estimator import (
    context_budget,
    estimate_repository_context,
    estimate_token_range,
    measure_indexable_corpus,
)
from anisguard_contract import EVIDENCE_PACKET_PROFILES


def test_token_range_and_context_modes_are_bounded():
    assert estimate_token_range(12) == {"lower": 3, "upper": 4}
    assert context_budget(0)["mode"] == "Saver"
    assert context_budget(20)["mode"] == "Balanced"
    assert context_budget(50)["mode"] == "Deep"
    assert context_budget(100)["mode"] == "Forensic"
    assert context_budget(100)["max_bytes"] == EVIDENCE_PACKET_PROFILES[-1]["max_bytes"]


def test_estimate_excludes_dependencies_and_separates_instruction_surfaces(
    tmp_path: Path,
):
    (tmp_path / "AGENTS.md").write_text("repo contract", encoding="utf-8")
    (tmp_path / "CLAUDE.md").write_text("claude contract", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("def run():\n    pass\n", encoding="utf-8")
    (tmp_path / "node_modules" / "pkg").mkdir(parents=True)
    (tmp_path / "node_modules" / "pkg" / "index.js").write_text(
        "x" * 10000, encoding="utf-8"
    )
    (tmp_path / "image.png").write_bytes(b"\x89PNG" + b"x" * 10000)

    report = estimate_repository_context(tmp_path, 20)

    assert report["aggregate_only"] is True
    assert report["indexable_corpus"]["files"] == 3
    assert report["indexable_corpus"]["characters"] < 100
    assert report["instruction_surfaces"]["antigravity"]["detected_files"] == 1
    assert report["instruction_surfaces"]["claude"]["detected_files"] == 1
    assert report["potential_context_delta"]["lower"] == 0


def test_corpus_measurement_fails_bounded_on_broad_tree(tmp_path: Path):
    for name in ("one", "two", "three"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "app.py").write_text("x = 1\n", encoding="utf-8")

    report = measure_indexable_corpus(tmp_path, max_directories=1)

    assert report["scan_truncated"] is True
    assert report["directories_scanned"] == 2
