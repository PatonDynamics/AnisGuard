"""Keep quality enumeration bounded without dropping maintained source."""

import os
from pathlib import Path

import pytest

from scripts import check_complexity


def test_source_enumeration_keeps_nested_and_hidden_python_files(tmp_path, monkeypatch):
    kept = ("root.py", "src/nested/module.py", ".local-tools/tool.py")
    for relative in kept + ("src/readme.md",):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# fixture\n")
    monkeypatch.setattr(check_complexity, "ROOT", tmp_path)
    assert set(check_complexity._source_files()) == set(kept)


def test_excluded_directories_are_not_opened_at_any_depth(tmp_path, monkeypatch):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "kept.py").write_text("# maintained\n")
    excluded_paths = set()
    for parent in (tmp_path, tmp_path / "src"):
        for name in check_complexity.EXCLUDED_PARTS:
            path = parent / name
            path.mkdir()
            (path / "retained.py").write_text("# excluded fixture\n")
            excluded_paths.add(path)
    original_scandir = os.scandir
    opened = set()

    def bounded_scandir(path):
        candidate = Path(path)
        assert candidate not in excluded_paths, f"Traversed excluded path: {candidate}"
        opened.add(candidate)
        return original_scandir(path)

    monkeypatch.setattr(check_complexity, "ROOT", tmp_path)
    monkeypatch.setattr(os, "scandir", bounded_scandir)
    assert check_complexity._source_files() == ["src/kept.py"]
    assert opened == {tmp_path, tmp_path / "src"}


def test_directory_symlinks_are_not_followed_but_file_symlinks_remain(
    tmp_path, monkeypatch
):
    root = tmp_path / "repo"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "outside.py").write_text("# must not be traversed\n")
    (root / "kept.py").write_text("# maintained\n")
    try:
        (root / "linked-dir").symlink_to(outside, target_is_directory=True)
        (root / "loop").symlink_to(root, target_is_directory=True)
        (root / "linked-file.py").symlink_to(root / "kept.py")
    except OSError as exc:
        pytest.skip(f"Fixture symlinks are unavailable: {exc}")
    monkeypatch.setattr(check_complexity, "ROOT", root)
    assert set(check_complexity._source_files()) == {"kept.py", "linked-file.py"}
