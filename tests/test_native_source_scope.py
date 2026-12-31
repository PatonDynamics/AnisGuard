"""Real native checks for optional active-source scope filtering."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from anisguard.controller.context_controller_native import (
    NativeEvidence,
    NativeEvidenceError,
    NativeSourceDriftError,
)


@pytest.fixture(scope="session")
def native_binary(experimental_core_binary):
    return experimental_core_binary


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_scope_filters_before_ranking_and_keeps_native_renderer_ids_valid(
    native_binary, tmp_path
):
    target = tmp_path / "allowed.py"
    distractor = tmp_path / "distractor.py"
    target.write_text("scope_rank_marker = True\n")
    distractor.write_text("scope_rank_marker = True\n" * 240)
    allowed = {"allowed.py": _sha256(target)}

    with NativeEvidence(native_binary, tmp_path) as native:
        assert native.experimental_protocol == 2
        assert "source_scope_filter_v1" in native.capabilities
        unfiltered = native.retrieve("scope_rank_marker", limit=1)
        assert unfiltered and unfiltered[0]["path"] == "distractor.py"

        scoped = native.retrieve("scope_rank_marker", limit=1, allowed_paths=allowed)
        assert [item["path"] for item in scoped] == ["allowed.py"]
        assert scoped[0]["source_sha256"] == allowed["allowed.py"]
        rendered = native.render("scope_rank_marker", [scoped[0]["id"]], max_lines=8)
        assert [item["id"] for item in rendered["emitted"]] == [scoped[0]["id"]]
        assert "scope_rank_marker" in rendered["packet"]


def test_empty_scope_returns_no_source_candidates(native_binary, tmp_path):
    (tmp_path / "source.py").write_text("empty_scope_marker = True\n")
    with NativeEvidence(native_binary, tmp_path) as native:
        assert native.retrieve("empty_scope_marker", allowed_paths={}) == []


def test_scope_limit_expands_to_allowlist_size_up_to_one_hundred(
    native_binary, tmp_path
):
    allowed = {}
    for index in range(30):
        path = tmp_path / "src" / f"module_{index:02}.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"wide_scope_marker = {index}\n")
        allowed[path.relative_to(tmp_path).as_posix()] = _sha256(path)

    with NativeEvidence(native_binary, tmp_path) as native:
        candidates = native.retrieve(
            "wide_scope_marker", limit=1, allowed_paths=allowed
        )
    assert len(candidates) == len(allowed)
    assert {item["path"] for item in candidates} == set(allowed)


def test_missing_or_stale_scope_hash_refuses_the_request(native_binary, tmp_path):
    source = tmp_path / "current.py"
    source.write_text("stale_scope_marker = True\n")
    wrong_hash = "0" * 64
    with NativeEvidence(native_binary, tmp_path) as native:
        with pytest.raises(NativeEvidenceError, match="SHA256"):
            native.retrieve(
                "stale_scope_marker",
                allowed_paths={"current.py": wrong_hash},
            )
        with pytest.raises(NativeEvidenceError, match="missing or unavailable"):
            native.retrieve(
                "stale_scope_marker",
                allowed_paths={"missing.py": wrong_hash},
            )


@pytest.mark.parametrize(
    ("path", "digest", "message"),
    [
        ("../outside.py", "a" * 64, "non-canonical relative path"),
        ("source.py", "A" * 64, "invalid path or SHA256"),
    ],
)
def test_native_protocol_rejects_malformed_scope_even_when_python_is_bypassed(
    native_binary, tmp_path, path, digest, message
):
    (tmp_path / "source.py").write_text("wire_scope_marker = True\n")
    with NativeEvidence(native_binary, tmp_path) as native:
        with pytest.raises(NativeEvidenceError, match=message):
            native._request(
                {
                    "op": "retrieve",
                    "query": "wire_scope_marker",
                    "tier": "source",
                    "allowed_paths": {path: digest},
                }
            )


def test_scope_refuses_repository_memory_and_reports_disk_drift(
    native_binary, tmp_path
):
    memory = tmp_path / ".agents" / "memory" / "episodic_memory.md"
    memory.parent.mkdir(parents=True)
    memory.write_text("memory_scope_marker must stay in its own tier\n")
    source = tmp_path / "source.py"
    source.write_text("disk_scope_marker = True\n")
    with NativeEvidence(native_binary, tmp_path) as native:
        with pytest.raises(NativeEvidenceError, match="non-source or generated"):
            native.retrieve(
                "memory_scope_marker",
                allowed_paths={
                    memory.relative_to(tmp_path).as_posix(): _sha256(memory)
                },
            )

        allowed = {"source.py": _sha256(source)}
        source.write_text("disk_scope_marker = False\n")
        with pytest.raises(
            NativeSourceDriftError, match="source index drifted"
        ) as error:
            native.retrieve("disk_scope_marker", allowed_paths=allowed)
        assert error.value.paths == ("source.py",)


@pytest.mark.parametrize(
    "allowed",
    [
        {"../outside.py": "a" * 64},
        {"./source.py": "a" * 64},
        {"src\\source.py": "a" * 64},
        {"source.py": "A" * 64},
    ],
)
def test_python_boundary_rejects_noncanonical_scope_inputs(allowed):
    native = NativeEvidence.__new__(NativeEvidence)
    native.capabilities = frozenset({"source_scope_filter_v1"})
    with pytest.raises(ValueError):
        native.retrieve("query", allowed_paths=allowed)


def test_scope_is_unavailable_without_native_capability_and_legacy_is_unchanged():
    native = NativeEvidence.__new__(NativeEvidence)
    requests = []
    native._request = lambda payload, deadline_s=None: (
        requests.append(payload)
        or {
            "candidates": [],
            "source_drift": False,
        }
    )
    assert native.retrieve("legacy query") == []
    assert "allowed_paths" not in requests[0]

    native.capabilities = frozenset({"source_built_index_v1"})
    with pytest.raises(NativeEvidenceError, match="lacks source_scope_filter_v1"):
        native.retrieve("scoped query", allowed_paths={})
    assert len(requests) == 1


def test_allowed_paths_is_source_tier_only():
    native = NativeEvidence.__new__(NativeEvidence)
    native.capabilities = frozenset({"source_scope_filter_v1"})
    with pytest.raises(NativeEvidenceError, match="only for the source tier"):
        native.retrieve("query", tier="core", allowed_paths={})


def test_scope_is_bounded_to_one_hundred_entries():
    native = NativeEvidence.__new__(NativeEvidence)
    native.capabilities = frozenset({"source_scope_filter_v1"})
    allowed = {f"src/{index}.py": "a" * 64 for index in range(101)}
    with pytest.raises(ValueError, match="100 source files"):
        native.retrieve("query", allowed_paths=allowed)


def test_memory_only_keeps_all_curated_memory_surfaces_and_excludes_source_and_journal(
    native_binary, tmp_path
):
    marker = "memory_surface_scope_marker"
    memory_dir = tmp_path / ".agents" / "memory"
    memory_dir.mkdir(parents=True)
    memory_names = {
        "core_memory.md",
        "episodic_memory.md",
        "archival_memory.md",
        "project_patterns.md",
        "pattern_archive.md",
    }
    for name in memory_names:
        (memory_dir / name).write_text(f"# {name}\n{marker} reviewed record\n")
    nested_memory = memory_dir / "nested" / "core_memory.md"
    nested_memory.parent.mkdir()
    nested_memory.write_text(f"# Nested alias\n{marker} is not a canonical tier file\n")
    (memory_dir / "work_journal.md").write_text(
        f"# Raw journal\n{marker} must remain excluded\n"
    )
    source = tmp_path / "unrelated_source.py"
    source.write_text((marker + " ") * 800)

    with NativeEvidence(native_binary, tmp_path) as native:
        assert "source_scope_filter_v1" in native.capabilities
        candidates = native.retrieve(marker, tier="all", limit=24, memory_only=True)

    found_paths = set()
    for item in candidates:
        path = Path(item["path"])
        found_paths.add(
            path.relative_to(tmp_path).as_posix()
            if path.is_absolute()
            else path.as_posix()
        )
    expected_paths = {f".agents/memory/{name}" for name in memory_names}
    assert found_paths == expected_paths


def test_memory_only_is_strictly_opt_in_and_requires_capability():
    native = NativeEvidence.__new__(NativeEvidence)
    requests = []
    native._request = lambda payload, deadline_s=None: (
        requests.append(payload)
        or {
            "candidates": [],
            "source_drift": False,
        }
    )
    assert native.retrieve("legacy all", tier="all") == []
    assert "memory_only" not in requests[0]

    native.capabilities = frozenset({"source_built_index_v1"})
    with pytest.raises(NativeEvidenceError, match="lacks source_scope_filter_v1"):
        native.retrieve("filtered all", tier="all", memory_only=True)
    assert len(requests) == 1


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"tier": "source"}, "only with the all tier"),
        ({"tier": "all", "allowed_paths": {}}, "cannot be combined"),
    ],
)
def test_memory_only_rejects_invalid_scope_combinations(kwargs, message):
    native = NativeEvidence.__new__(NativeEvidence)
    native.capabilities = frozenset({"source_scope_filter_v1"})
    with pytest.raises(NativeEvidenceError, match=message):
        native.retrieve("query", memory_only=True, **kwargs)


@pytest.mark.parametrize("value", [1, "true", None])
def test_memory_only_requires_a_boolean(value):
    native = NativeEvidence.__new__(NativeEvidence)
    with pytest.raises(ValueError, match="must be a boolean"):
        native.retrieve("query", memory_only=value)
