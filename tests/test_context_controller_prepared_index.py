"""Fresh native processes verify source and preserve retired prepared artifacts."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

from anisguard.controller.context_controller_native import (
    NativeEvidence,
    NativeSourceDriftError,
)

CACHE_RELATIVE = Path(".agents/experimental-controller/prepared-index.bin")
SNAPSHOT_RELATIVE = Path(".agents/working/gem-core-index-snapshot-v3.bin")


def start(root, binary):
    return NativeEvidence(binary, root)


def cache_path(root):
    return root / CACHE_RELATIVE


def prepare(root):
    source = root / "module.py"
    source.write_text("def answer():\n    return 42\n")
    return source


@pytest.mark.skipif(
    sys.platform != "linux", reason="strong stat identity for snapshot reuse"
)
def test_opted_in_snapshot_matches_source_and_rebuilds_only_changed_files(
    tmp_path, experimental_core_binary
):
    target = tmp_path / SNAPSHOT_RELATIVE
    target.parent.mkdir(parents=True)
    source = prepare(tmp_path)
    (tmp_path / "readme.md").write_text(
        "# Answer guide\nAn answer lives in the module.\n"
    )
    memory = tmp_path / ".agents/memory"
    memory.mkdir()
    (memory / "core_memory.md").write_text(
        "# A record\nunique_snapshot_memory_sentinel\n"
    )
    nested = tmp_path / "children" / ".agents" / "memory"
    nested.mkdir(parents=True)
    (nested / "core_memory.md").write_text(
        "# Nested\nnested_snapshot_memory_sentinel\n"
    )

    def evidence(native):
        candidates = native.retrieve("answer")
        rendered = native.render("answer", [item["id"] for item in candidates])
        return (
            native.index_revision,
            candidates,
            rendered["packet"],
            rendered["emitted"],
        )

    with start(tmp_path, experimental_core_binary) as plain:
        original = evidence(plain)
    with NativeEvidence(
        experimental_core_binary, tmp_path, use_source_snapshot=True
    ) as seeded:
        assert seeded.prepared_index["reused"] is False
        assert seeded.finish_preparation()["saved"] is True
        assert evidence(seeded) == original
    assert target.stat().st_mode & 0o077 == 0
    original_snapshot = target.read_bytes()
    assert b"unique_snapshot_memory_sentinel" not in original_snapshot
    assert b"nested_snapshot_memory_sentinel" not in original_snapshot
    with NativeEvidence(
        experimental_core_binary, tmp_path, use_source_snapshot=True
    ) as warm:
        assert warm.prepared_index["snapshot_reused_sources"] == 2
        assert warm.prepared_index["saved"] is False
        assert evidence(warm) == original
        old_candidate = warm.retrieve("module.py:2")[0]
        before = source.stat()
        source.write_text("def answer():\n    return 43\n")
        os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
        with pytest.raises(NativeSourceDriftError):
            warm.render("answer", [old_candidate["id"]])
    with NativeEvidence(
        experimental_core_binary, tmp_path, use_source_snapshot=True
    ) as changed:
        assert changed.prepared_index["snapshot_reused_sources"] == 1
        assert changed.prepared_index["saved"] is True
        changed_evidence = evidence(changed)
        assert changed_evidence[0] != original[0]
    with start(tmp_path, experimental_core_binary) as fresh:
        assert evidence(fresh) == changed_evidence


@pytest.mark.skipif(
    sys.platform != "linux", reason="snapshot persistence is Linux-only"
)
@pytest.mark.parametrize(
    "kind", ["corrupt", "foreign", "symlink", "hardlink", "public"]
)
def test_opted_in_snapshot_refuses_and_preserves_unsafe_artifact(
    tmp_path, experimental_core_binary, kind
):
    repo = tmp_path / "repo"
    target = repo / SNAPSHOT_RELATIVE
    target.parent.mkdir(parents=True)
    source = prepare(repo)
    original = tmp_path / "original"
    original.write_bytes(b"owner cache sentinel\x00")
    original.chmod(0o600)
    if kind == "symlink":
        target.symlink_to(original)
    elif kind == "hardlink":
        target.hardlink_to(original)
    elif kind == "foreign":
        other = tmp_path / "other"
        (other / SNAPSHOT_RELATIVE).parent.mkdir(parents=True)
        prepare(other)
        with NativeEvidence(
            experimental_core_binary, other, use_source_snapshot=True
        ) as seeded:
            assert seeded.prepared_index["saved"] is True
        shutil.copy2(other / SNAPSHOT_RELATIVE, target)
    else:
        shutil.copy2(original, target)
        if kind == "public":
            target.chmod(0o644)
    before = target.read_bytes(), target.lstat()
    with NativeEvidence(
        experimental_core_binary, repo, use_source_snapshot=True
    ) as native:
        assert_source_authoritative(native)
        assert native.retrieve("answer")[0]["content"] == source.read_text()
    after = target.lstat()
    assert target.read_bytes() == before[0]
    assert (
        after.st_ino == before[1].st_ino and after.st_mtime_ns == before[1].st_mtime_ns
    )


def assert_source_authoritative(native):
    assert native.prepared_index["reused"] is False
    assert native.prepared_index["status"] == "source_authoritative"
    assert native.prepared_index["complete"] is True
    assert native.prepared_index["saved"] is False


def test_each_fresh_process_builds_same_index_from_source_without_cache(
    tmp_path, experimental_core_binary
):
    source = prepare(tmp_path)
    before = source.read_text()

    with start(tmp_path, experimental_core_binary) as first:
        assert "joint_meaning_evidence_v1" in first.capabilities
        assert_source_authoritative(first)
        ids = [row["id"] for row in first.retrieve("answer", limit=3)]
        revision = first.index_revision
        assert first.startup_timings_ms["build_total"] > 0
        assert not cache_path(tmp_path).exists()

    with start(tmp_path, experimental_core_binary) as second:
        assert_source_authoritative(second)
        assert second.index_revision == revision
        candidates = second.retrieve("answer", limit=3)
        assert [row["id"] for row in candidates] == ids
        assert candidates[0]["path"] == "module.py"
        assert candidates[0]["content"] == before
        assert second.startup_timings_ms["build_total"] > 0
        assert not cache_path(tmp_path).exists()


def test_finish_preparation_is_a_completed_noop_without_saved_cache(
    tmp_path, experimental_core_binary
):
    prepare(tmp_path)
    with start(tmp_path, experimental_core_binary) as native:
        assert_source_authoritative(native)
        result = native.finish_preparation()
        assert result["complete"] is True
        assert result["saved"] is False
        assert result["status"] == "source_authoritative"
        assert result["overlap_supported"] is False
        assert native.finish_preparation() == result
    assert not cache_path(tmp_path).exists()


def test_source_drift_refuses_old_candidate_and_restart_reads_current_source(
    tmp_path, experimental_core_binary
):
    source = prepare(tmp_path)
    with start(tmp_path, experimental_core_binary) as native:
        assert_source_authoritative(native)
        old_revision = native.index_revision
        old_candidate = native.retrieve("answer")[0]
        source.write_text("def changed_answer():\n    return 43\n")
        with pytest.raises(
            NativeSourceDriftError, match="source index drifted"
        ) as error:
            native.render("answer", [old_candidate["id"]])
        assert error.value.paths == ("module.py",)
        assert native.last_response["source_drift"] is True
        assert native.last_response["emitted"] == []
        assert native.last_response["omitted_ids"] == [old_candidate["id"]]

    with start(tmp_path, experimental_core_binary) as restarted:
        assert_source_authoritative(restarted)
        assert restarted.index_revision != old_revision
        current = restarted.retrieve("answer")
        assert current
        assert current[0]["path"] == "module.py"
        assert "return 43" in current[0]["content"]
    assert not cache_path(tmp_path).exists()


@pytest.mark.parametrize(
    "mutation",
    [
        "new",
        "changed",
        "deleted",
        "replaced",
        "backdated",
        "source_symlink",
        "directory_symlink",
    ],
)
def test_restart_indexes_the_current_source_set_after_mutation(
    tmp_path, mutation, experimental_core_binary
):
    source = prepare(tmp_path)
    nested = tmp_path / "nested"
    nested.mkdir()
    helper = nested / "helper.py"
    helper.write_text("helper_value = 7\n")
    with start(tmp_path, experimental_core_binary) as first:
        assert_source_authoritative(first)
        before = first.index_revision

    original_stat = source.stat()
    if mutation == "new":
        (tmp_path / "new.py").write_text("new_value = 7\n")
    elif mutation == "changed":
        source.write_text("def answer():\n    return 43\n")
    elif mutation == "deleted":
        source.unlink()
    elif mutation == "replaced":
        replacement = tmp_path / "replacement.tmp"
        replacement.write_bytes(source.read_bytes())
        replacement.replace(source)
    elif mutation == "backdated":
        source.write_text("def answer():\n    return 43\n")
        os.utime(source, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
    elif mutation == "source_symlink":
        moved = tmp_path / "held.original"
        source.rename(moved)
        source.symlink_to(moved)
    else:
        stored = tmp_path / "stored.original"
        nested.rename(stored)
        nested.symlink_to(stored, target_is_directory=True)

    with start(tmp_path, experimental_core_binary) as after:
        assert_source_authoritative(after)
        assert after.index_revision != before
        if mutation in {"new", "changed", "replaced", "backdated"}:
            query = "new_value" if mutation == "new" else "answer"
            current = after.retrieve(query)
            assert current
            expected_path = "new.py" if mutation == "new" else "module.py"
            assert current[0]["path"] == expected_path
            if mutation in {"changed", "backdated"}:
                assert "return 43" in current[0]["content"]
        elif mutation in {"deleted", "source_symlink"}:
            assert after.retrieve("answer") == []
        else:
            current = after.retrieve("helper_value")
            assert current
            assert current[0]["path"] == "stored.original/helper.py"
    assert not cache_path(tmp_path).exists()


def test_relocated_root_ignores_and_preserves_existing_artifact(
    tmp_path, experimental_core_binary
):
    root = tmp_path / "root"
    root.mkdir()
    prepare(root)
    with start(root, experimental_core_binary) as first:
        assert_source_authoritative(first)
        revision = first.index_revision

    held = tmp_path / "held"
    root.rename(held)
    root.mkdir()
    source = prepare(root)
    artifact = cache_path(root)
    artifact.parent.mkdir(parents=True)
    artifact.write_bytes(b"stale source cache sentinel\x00\xff")
    original_artifact = artifact.read_bytes()

    with start(root, experimental_core_binary) as after:
        assert_source_authoritative(after)
        assert after.index_revision != revision
        current = after.retrieve("answer")
        assert current and current[0]["path"] == "module.py"
        assert current[0]["content"] == source.read_text()
    assert artifact.read_bytes() == original_artifact


def test_malformed_artifact_is_ignored_and_left_unchanged(
    tmp_path, experimental_core_binary
):
    source = prepare(tmp_path)
    artifact = cache_path(tmp_path)
    artifact.parent.mkdir(parents=True)
    artifact.write_bytes(b"malformed prepared artifact\x00")
    original_artifact = artifact.read_bytes()

    with start(tmp_path, experimental_core_binary) as native:
        assert_source_authoritative(native)
        current = native.retrieve("answer")
        assert current and current[0]["path"] == "module.py"
        assert current[0]["content"] == source.read_text()
    assert artifact.read_bytes() == original_artifact


def test_derived_episodes_do_not_change_source_index_or_enter_retrieval(
    tmp_path, experimental_core_binary
):
    prepare(tmp_path)
    with start(tmp_path, experimental_core_binary) as first:
        assert_source_authoritative(first)
        revision = first.index_revision

    generated = tmp_path / ".agents/experimental-controller/episodes.json"
    generated.parent.mkdir(parents=True)
    generated.write_text('{"text":"derived observation"}')
    with start(tmp_path, experimental_core_binary) as second:
        assert_source_authoritative(second)
        assert second.index_revision == revision
        assert all(
            "episodes.json" not in row["path"]
            for row in second.retrieve("derived observation")
        )
    assert not cache_path(tmp_path).exists()


def test_cache_directory_symlink_is_not_read_or_written(
    tmp_path, experimental_core_binary
):
    repo = tmp_path / "repo"
    repo.mkdir()
    prepare(repo)
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    sentinel = foreign / "keep.bin"
    sentinel.write_bytes(b"foreign sentinel")
    (repo / ".agents").mkdir()
    controller_dir = repo / ".agents/experimental-controller"
    controller_dir.symlink_to(foreign, target_is_directory=True)

    with start(repo, experimental_core_binary) as native:
        assert_source_authoritative(native)
        current = native.retrieve("answer")
        assert current and current[0]["path"] == "module.py"

    assert controller_dir.is_symlink()
    assert sentinel.read_bytes() == b"foreign sentinel"
    assert list(foreign.iterdir()) == [sentinel]


def test_cache_file_symlink_is_ignored_and_preserved(
    tmp_path, experimental_core_binary
):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = prepare(repo)
    generated = repo / ".agents/experimental-controller"
    generated.mkdir(parents=True)
    protected = tmp_path / "protected"
    protected.write_bytes(b"preserve this exact content")
    artifact = generated / "prepared-index.bin"
    artifact.symlink_to(protected)

    with start(repo, experimental_core_binary) as native:
        assert_source_authoritative(native)
        current = native.retrieve("answer")
        assert current and current[0]["path"] == "module.py"
        assert current[0]["content"] == source.read_text()

    assert artifact.is_symlink()
    assert artifact.resolve() == protected
    assert protected.read_bytes() == b"preserve this exact content"
