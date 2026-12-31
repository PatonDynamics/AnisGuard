"""Integration checks for the explicitly selected, read-only native replay port."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from anisguard.controller.context_controller_native import (
    NativeEvidence,
    NativeEvidenceError,
)

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def native_binary(experimental_core_binary):
    return experimental_core_binary


@pytest.fixture
def source_repo(tmp_path):
    source = tmp_path / "engine.py"
    lines = [f"padding_{line} = {line}\n" for line in range(1, 131)]
    lines[9] = "alpha_result = 'orion anchor one'\n"
    lines[104] = "omega_result = 'orion anchor two'\n"
    source.write_text("".join(lines))
    return tmp_path


@pytest.fixture
def stalled_native_script(tmp_path):
    def create(*, ready, readiness=None):
        path = tmp_path / ("request-stall" if ready else "startup-stall")
        readiness = json.dumps(
            readiness
            or {
                "ready": True,
                "index_revision": "fixture-index",
                "experimental_protocol": 2,
                "capabilities": ["source_built_index_v1"],
                "prepared_index": {
                    "reused": False,
                    "status": "source_authoritative",
                    "complete": True,
                    "saved": False,
                    "overlap_requested": False,
                    "ranking_prepared": True,
                },
            }
        )
        path.write_text(
            "#!"
            + sys.executable
            + "\nimport time\n"
            + ("print(" + repr(readiness) + ", flush=True)\n" if ready else "")
            + "time.sleep(60)\n"
        )
        path.chmod(0o755)
        return path

    return create


@pytest.mark.parametrize(
    ("readiness", "message"),
    [
        (
            {
                "ready": True,
                "index_revision": "old-fixture-index",
                "experimental_protocol": 2,
                "capabilities": ["source_built_index_v1"],
            },
            "source-index readiness is invalid",
        ),
        (
            {
                "ready": True,
                "index_revision": "old-fixture-index",
                "experimental_protocol": 1,
                "capabilities": ["source_built_index_v1"],
                "prepared_index": {},
            },
            "protocol does not match",
        ),
        (
            {
                "ready": True,
                "index_revision": "old-fixture-index",
                "experimental_protocol": 2,
                "capabilities": ["source_built_index_v1", "prepared_index_v2"],
                "prepared_index": {},
            },
            "removed persistent prepared-index lifecycle",
        ),
        (
            {"event": "retrieve", "index_revision": "wrong-first-event"},
            "did not acknowledge readiness",
        ),
    ],
)
@pytest.mark.parametrize("defer_readiness", [False, True])
def test_startup_refuses_binaries_without_the_current_source_contract(
    stalled_native_script, source_repo, readiness, message, defer_readiness
):
    with pytest.raises(NativeEvidenceError, match=message):
        with NativeEvidence(
            stalled_native_script(ready=True, readiness=readiness),
            source_repo,
            defer_readiness=defer_readiness,
        ) as native:
            assert native.startup_pending
            native.retrieve("orion")


def test_deferred_native_startup_uses_the_original_absolute_deadline(
    stalled_native_script, source_repo
):
    deadline = time.monotonic() - 1
    native = NativeEvidence(
        stalled_native_script(ready=False),
        source_repo,
        cleanup_deadline=deadline,
        defer_readiness=True,
    )
    assert native.startup_pending and native.process_alive
    with pytest.raises(TimeoutError, match="timed out"):
        native.retrieve("orion", deadline_s=10)
    _assert_native_cleanup_completed(native)
    assert not native.process_alive


def test_close_before_deferred_readiness_does_not_wait_for_a_ready_reply(
    stalled_native_script, source_repo, monkeypatch
):
    native = NativeEvidence(
        stalled_native_script(ready=False), source_repo, defer_readiness=True
    )
    monkeypatch.setattr(
        native, "_read_response", lambda *_: pytest.fail("close read a ready reply")
    )
    native.close()
    assert not native.process_alive and not native.startup_pending
    with pytest.raises(NativeEvidenceError, match="closed"):
        native.retrieve("orion")


def _track_native_waits(monkeypatch, process):
    waits = []
    original = process.wait

    def tracked(timeout=None):
        waits.append(timeout)
        return original(timeout=timeout)

    monkeypatch.setattr(process, "wait", tracked)
    return waits


def _assert_native_cleanup_completed(native):
    cleanup = native._cleanup_thread
    assert cleanup is not None
    cleanup.join(2)
    assert not cleanup.is_alive()
    assert native._process.poll() is not None
    assert native._process.stdin.closed and native._process.stdout.closed


@pytest.mark.parametrize("explicit_deadline", [False, True])
def test_timed_out_startup_has_no_synchronous_cleanup_tail(
    stalled_native_script, source_repo, monkeypatch, explicit_deadline
):
    from anisguard.controller import context_controller_native as native_module

    original = native_module.subprocess.Popen
    waits = []

    def capture(*args, **kwargs):
        process = original(*args, **kwargs)
        waits.append(_track_native_waits(monkeypatch, process))
        return process

    monkeypatch.setattr(native_module.subprocess, "Popen", capture)
    native = NativeEvidence.__new__(NativeEvidence)
    cleanup_deadline = time.monotonic() + 0.04 if explicit_deadline else None
    original_read = NativeEvidence._read_response

    def read(self, deadline=None):
        if explicit_deadline:
            assert deadline <= cleanup_deadline
        return original_read(self, deadline)

    monkeypatch.setattr(NativeEvidence, "_read_response", read)
    with pytest.raises(TimeoutError, match="timed out"):
        native.__init__(
            stalled_native_script(ready=False),
            source_repo,
            timeout=0.08,
            cleanup_deadline=cleanup_deadline,
        )

    assert waits and all(timeout is None for timeout in waits[0])
    _assert_native_cleanup_completed(native)


def test_timed_out_request_has_no_synchronous_cleanup_tail(
    stalled_native_script, source_repo, monkeypatch
):
    native = NativeEvidence(stalled_native_script(ready=True), source_repo)
    waits = _track_native_waits(monkeypatch, native._process)
    with pytest.raises(TimeoutError, match="timed out"):
        native.retrieve("orion", deadline_s=0.04)

    assert all(timeout is None for timeout in waits)
    _assert_native_cleanup_completed(native)
    assert not native.process_alive
    with pytest.raises(NativeEvidenceError, match="closed"):
        native.retrieve("orion")


def test_normal_lifecycle_close_keeps_synchronous_cleanup_allowance(
    stalled_native_script, source_repo, monkeypatch
):
    native = NativeEvidence(stalled_native_script(ready=True), source_repo)
    waits = _track_native_waits(monkeypatch, native._process)
    native.close()
    assert waits == [0.25, 1]
    assert native._process.poll() is not None
    assert native._process.stdin.closed and native._process.stdout.closed


def test_cleanup_waits_only_within_remaining_absolute_deadline(
    stalled_native_script, source_repo, monkeypatch
):
    native = NativeEvidence(stalled_native_script(ready=True), source_repo)
    waits = _track_native_waits(monkeypatch, native._process)
    try:
        native.close(cleanup_deadline=time.monotonic() + 0.04)
    finally:
        native.close()

    _assert_native_cleanup_completed(native)
    synchronous = [timeout for timeout in waits if timeout is not None]
    assert len(synchronous) == 1 and 0 < synchronous[0] <= 0.04


def test_hash_bound_source_plan_unions_and_renders_zero_overlap_relation_chain(
    native_binary, tmp_path
):
    files = {
        "caller.py": "def invoke_callee():\n    return call_callee()  # CALLER_MARKER\n",
        "callee.py": "def call_callee():\n    return build_result()  # CALLEE_MARKER\n",
        "consumer.py": 'def build_result():\n    return {"ok": True}  # CONSUMER_MARKER\n',
    }
    for name, content in files.items():
        (tmp_path / name).write_text(content)
    hashes = {
        name: hashlib.sha256(content.encode()).hexdigest()
        for name, content in files.items()
    }
    plan = {
        "schema_version": 1,
        "strategy": "dense_spatial",
        "max_pool": 10,
        "anchors": [
            {
                "path": name,
                "source_sha256": hashes[name],
                "line_start": 1,
                "line_end": 2,
                "role": role,
                "required": True,
            }
            for name, role in (
                ("caller.py", "active"),
                ("callee.py", "callee"),
                ("consumer.py", "consumer"),
            )
        ],
        "relations": [
            {
                "source_path": "caller.py",
                "source_sha256": hashes["caller.py"],
                "target_path": "callee.py",
                "target_sha256": hashes["callee.py"],
                "kind": "calls",
            },
            {
                "source_path": "callee.py",
                "source_sha256": hashes["callee.py"],
                "target_path": "consumer.py",
                "target_sha256": hashes["consumer.py"],
                "kind": "consumed_by",
            },
        ],
    }
    with NativeEvidence(native_binary, tmp_path) as native:
        candidates = native.retrieve(
            "zero_overlap_query_marker", limit=1, source_plan=plan
        )
        by_path = {candidate["path"]: candidate for candidate in candidates}
        assert set(by_path) == set(files)
        assert by_path["caller.py"]["selection_role"] == "active"
        assert native.last_source_selection["strategy"] == "dense_spatial"
        assert native.last_source_selection["dense_execution"] is True
        assert native.last_source_selection["dense_vectors_computed"] >= 3
        assert native.last_source_selection["dense_clusters_formed"] >= 1
        protected = native.last_source_selection["protected_ids"]
        assert set(protected) == {by_path[name]["id"] for name in files}
        rendered = native.render(
            "zero_overlap_query_marker",
            [by_path[name]["id"] for name in ("caller.py", "callee.py", "consumer.py")],
        )
        for marker in ("CALLER_MARKER", "CALLEE_MARKER", "CONSUMER_MARKER"):
            assert marker in rendered["packet"]
        assert {item["id"] for item in rendered["emitted"]} == {
            by_path[name]["id"] for name in files
        }
        shadow_plan = {**plan, "strategy": "bm25", "shadow_strategy": "dense_spatial"}
        native.retrieve("zero_overlap_query_marker", limit=1, source_plan=shadow_plan)
        assert native.last_source_selection["strategy"] == "bm25"
        assert native.last_source_selection["dense_execution"] is False
        assert native.last_source_selection["shadow_execution"] is True
        assert native.last_source_selection["shadow_dense_vectors_computed"] >= 3
        assert len(native.last_source_selection["shadow_candidate_ids"]) >= 3
        optional_plan = {**plan, "strategy": "bm25", "anchors": plan["anchors"][:1]}
        native.retrieve("zero_overlap_query_marker", limit=1, source_plan=optional_plan)
        assert len(native.last_source_selection["protected_ids"]) == 1
        omissions = native.last_source_selection["omissions"]
        assert {
            item["path"] for item in omissions if item["reason"] == "result_limit"
        } == {"callee.py", "consumer.py"}
        assert native.last_source_selection["cache_hit"] is False
        assert native.last_source_selection["computed_now"] is True
        native.retrieve("zero_overlap_query_marker", limit=1, source_plan=optional_plan)
        assert native.last_source_selection["cache_hit"] is True
        assert native.last_source_selection["computed_now"] is False


def test_source_plan_old_capability_refuses_before_request(monkeypatch):
    native = NativeEvidence.__new__(NativeEvidence)
    native.capabilities = frozenset({"source_built_index_v1", "source_scope_filter_v1"})

    def unexpected_request(*args, **kwargs):
        pytest.fail(
            "source_plan reached a binary that did not advertise source_plan_v1"
        )

    monkeypatch.setattr(native, "_request", unexpected_request, raising=False)
    plan = {
        "schema_version": 1,
        "strategy": "bm25",
        "max_pool": 1,
        "anchors": [],
        "relations": [],
    }
    with pytest.raises(NativeEvidenceError, match="lacks source_plan_v1"):
        native.retrieve("query", source_plan=plan)


def test_source_plan_rejects_stale_and_protected_paths(native_binary, tmp_path):
    source = tmp_path / "public.py"
    source.write_text("def public_entry():\n    return 5\n")
    genesis = tmp_path / ".agents/memory/project_genesis.md"
    core = tmp_path / ".agents/memory/core_memory.md"
    genesis.parent.mkdir(parents=True)
    genesis.write_text("protected genesis private foundation\n")
    core.write_text("protected repository memory\n")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()

    def plan(path, source_hash):
        return {
            "schema_version": 1,
            "strategy": "bm25",
            "max_pool": 10,
            "anchors": [
                {
                    "path": path,
                    "source_sha256": source_hash,
                    "line_start": 1,
                    "line_end": 2,
                    "role": "active",
                    "required": True,
                }
            ],
            "relations": [],
        }

    with NativeEvidence(native_binary, tmp_path) as native:
        with pytest.raises(NativeEvidenceError, match="stale, foreign, or ineligible"):
            native.retrieve(
                "no_matching_query", source_plan=plan("public.py", "0" * 64)
            )
        with pytest.raises(ValueError, match="non-canonical relative path"):
            native.retrieve(
                "no_matching_query", source_plan=plan("../outside.py", "0" * 64)
            )
        with pytest.raises(
            ValueError, match="source_plan path is outside supplied allowed_paths"
        ):
            native.retrieve(
                "no_matching_query",
                allowed_paths={"public.py": digest},
                source_plan=plan("other.py", digest),
            )
        allowed = native.retrieve(
            "no_matching_query",
            allowed_paths={"public.py": digest},
            source_plan=plan("public.py", digest),
        )
        assert allowed and allowed[0]["path"] == "public.py"
        for protected_path in (genesis, core):
            protected_hash = hashlib.sha256(protected_path.read_bytes()).hexdigest()
            with pytest.raises(
                NativeEvidenceError, match="stale, foreign, or ineligible"
            ):
                native.retrieve(
                    "no_matching_query",
                    source_plan=plan(
                        protected_path.relative_to(tmp_path).as_posix(), protected_hash
                    ),
                )
            with pytest.raises(
                NativeEvidenceError, match="stale, foreign, or ineligible"
            ):
                native._request(
                    {
                        "op": "retrieve",
                        "query": "no_matching_query",
                        "tier": "source",
                        "source_plan": {
                            "schema_version": 1,
                            "strategy": "bm25",
                            "max_pool": 10,
                            "anchors": [
                                {
                                    "path": protected_path.relative_to(
                                        tmp_path
                                    ).as_posix(),
                                    "source_sha256": protected_hash,
                                    "line_start": 1,
                                    "line_end": 1,
                                    "role": "active",
                                    "required": True,
                                }
                            ],
                            "relations": [],
                        },
                    }
                )


def test_native_source_plan_rejects_noninteger_pool_and_unknown_fields(
    native_binary, tmp_path
):
    (tmp_path / "entry.py").write_text("def entry():\n    return 1\n")
    with NativeEvidence(native_binary, tmp_path) as native:
        for max_pool in (1.5, True, "1"):
            payload = {
                "op": "retrieve",
                "query": "unrelated",
                "tier": "source",
                "source_plan": {
                    "schema_version": 1,
                    "strategy": "bm25",
                    "max_pool": max_pool,
                    "anchors": [],
                    "relations": [],
                },
            }
            with pytest.raises(
                NativeEvidenceError, match="max_pool must be a positive integer token"
            ):
                native._request(payload)
        payload["source_plan"]["unexpected"] = "reject"
        payload["source_plan"]["max_pool"] = 1
        with pytest.raises(NativeEvidenceError, match="unknown field"):
            native._request(payload)


def test_source_plan_cache_tracks_unissued_verified_relation_paths(
    native_binary, tmp_path
):
    caller = tmp_path / "caller.py"
    callee = tmp_path / "callee.py"
    caller.write_text("def caller():\n    return 4\n")
    callee.write_text("def callee():\n    return 4\n")

    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    plan = {
        "schema_version": 1,
        "strategy": "bm25",
        "max_pool": 2,
        "anchors": [],
        "relations": [
            {
                "source_path": "caller.py",
                "source_sha256": digest(caller),
                "target_path": "callee.py",
                "target_sha256": digest(callee),
                "kind": "calls",
            }
        ],
    }
    with NativeEvidence(native_binary, tmp_path) as native:
        native.retrieve("query_with_no_shared_terms", limit=1, source_plan=plan)
        callee.write_text("def callee():\n    return 5\n")
        with pytest.raises(NativeEvidenceError, match="changed since indexing"):
            native.retrieve("query_with_no_shared_terms", limit=1, source_plan=plan)


@pytest.mark.parametrize(("start", "end"), [(40, 41), (2, 40)])
def test_source_plan_refuses_required_anchor_range_beyond_eof(
    native_binary, tmp_path, start, end
):
    source = tmp_path / "short.py"
    source.write_text("def short():\n    return 1\n")
    plan = {
        "schema_version": 1,
        "strategy": "bm25",
        "max_pool": 10,
        "anchors": [
            {
                "path": "short.py",
                "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                "line_start": start,
                "line_end": end,
                "role": "active",
                "required": True,
            }
        ],
        "relations": [],
    }
    with NativeEvidence(native_binary, tmp_path) as native:
        with pytest.raises(
            NativeEvidenceError,
            match="required source_plan anchor range is not fully covered",
        ):
            native.retrieve("unrelated_query", source_plan=plan)


def test_source_plan_reports_optional_uncovered_and_oversize_windows(
    native_binary, tmp_path
):
    short = tmp_path / "short.py"
    short.write_text("def short():\n    return 1\n")
    oversized = tmp_path / "oversized.py"
    oversized.write_text("payload = '" + ("x" * 70000) + "'\n")

    def anchor(path, start, end, required=False):
        return {
            "path": path.name,
            "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "line_start": start,
            "line_end": end,
            "role": "active",
            "required": required,
        }

    plan = {
        "schema_version": 1,
        "strategy": "bm25",
        "max_pool": 10,
        "anchors": [anchor(short, 40, 41), anchor(oversized, 1, 1)],
        "relations": [],
    }
    with NativeEvidence(native_binary, tmp_path) as native:
        native.retrieve("query_with_no_matches", source_plan=plan)
        omissions = native.last_source_selection["omissions"]
        assert {item["reason"] for item in omissions} >= {
            "anchor_range_unindexed",
            "oversize_optional_window",
        }


def test_no_source_plan_keeps_baseline_retrieval_metadata_unset(
    native_binary, tmp_path
):
    (tmp_path / "entry.py").write_text("def entry():\n    return 7\n")
    with NativeEvidence(native_binary, tmp_path) as native:
        assert native.retrieve("query_with_no_shared_terms") == []
        assert native.last_source_selection is None


def test_real_bm25_windows_scoped_identity_and_actual_emission(
    native_binary, source_repo
):
    preparation = Path(".agents/experimental-controller/prepared-index.bin")
    preparation_path = source_repo / preparation
    preparation_path.parent.mkdir(parents=True)
    sentinel = b"preserve-existing-prepared-index-sentinel\x00"
    preparation_path.write_bytes(sentinel)
    before = {
        path.relative_to(source_repo): path.read_bytes()
        for path in source_repo.rglob("*")
        if path.is_file()
    }
    with NativeEvidence(native_binary, source_repo) as native:
        prepared = native.prepared_index
        assert prepared["reused"] is False
        assert prepared["status"] == "source_authoritative"
        assert prepared["complete"] is True
        assert prepared["saved"] is False
        preparation_result = native.finish_preparation()
        assert preparation_result["complete"] is True
        assert preparation_result["status"] == "source_authoritative"
        assert preparation_result["saved"] is False
        assert preparation_result["overlap_supported"] is False
        candidates = native.retrieve("orion anchor", limit=24)
        assert len(candidates) >= 2
        assert all(
            item["score"] > 0 and item["path"] == "engine.py" for item in candidates
        )
        expected_hash = hashlib.sha256(
            (source_repo / "engine.py").read_bytes()
        ).hexdigest()
        assert {item["source_sha256"] for item in candidates} == {expected_hash}
        starts = {item["line_start"] for item in candidates}
        assert min(starts) < 50 < max(starts)
        selected = [
            min(candidates, key=lambda item: item["line_start"]),
            max(candidates, key=lambda item: item["line_start"]),
        ]
        result = native.render(
            "orion anchor", [item["id"] for item in selected], max_lines=40
        )
        assert len(result["emitted"]) == 2
        assert not result["omitted_ids"] and not result["source_drift"]
        assert "anchor one" in result["packet"] and "anchor two" in result["packet"]
        actual_lines = [
            int(value)
            for value in re.findall(r"^(\d+) \| ", result["packet"], re.MULTILINE)
        ]
        assert actual_lines == [
            line for item in result["emitted"] for line in item["line_numbers"]
        ]
        assert result["packet_bytes"] == len(result["packet"].encode()) <= 8192
        assert len(actual_lines) <= 40
        assert native.startup_ms > 0 and native.last_timings_ms["native"] >= 0
    after = {
        path.relative_to(source_repo): path.read_bytes()
        for path in source_repo.rglob("*")
        if path.is_file()
    }
    # Startup must use the source-built index and leave any old artifact alone.
    assert after == before
    assert after[preparation] == sentinel


def test_exact_line_locator_finds_nonlexical_file(native_binary, source_repo):
    with NativeEvidence(native_binary, source_repo) as native:
        candidates = native.retrieve("engine.py:105")
        assert candidates and candidates[0]["path"] == "engine.py"
        assert candidates[0]["line_start"] <= 105 <= candidates[0]["line_end"]


def test_selected_order_and_line_sharing_keep_companion_bodies(
    native_binary, source_repo
):
    (source_repo / "correction.md").write_text(
        "Current orion correction: explanation preserves production defaults.\n"
    )
    (source_repo / "settings.md").write_text("orion saved depth is 70.\n")
    with NativeEvidence(native_binary, source_repo) as native:
        correction = native.retrieve("correction.md:1")[0]
        source = native.retrieve("engine.py:10")[0]
        settings = native.retrieve("settings.md:1")[0]
        chosen = [correction["id"], source["id"], settings["id"]]
        result = native.render("orion anchor one", chosen, max_lines=12)
        assert [item["id"] for item in result["emitted"]] == chosen
        assert all(item["line_numbers"] for item in result["emitted"])
        assert sum(len(item["line_numbers"]) for item in result["emitted"]) <= 12
        assert "preserves production defaults" in result["packet"]
        assert "anchor one" in result["packet"]
        assert "depth is 70" in result["packet"]


@pytest.mark.parametrize("defer_readiness", [False, True])
def test_stale_identity_is_omitted_and_never_silently_rebound(
    native_binary, source_repo, defer_readiness
):
    from anisguard.controller.context_controller_native import NativeSourceDriftError

    with NativeEvidence(
        native_binary, source_repo, defer_readiness=defer_readiness
    ) as native:
        candidate = native.retrieve("orion anchor", limit=1)[0]
        revision = native.index_revision
        source = source_repo / "engine.py"
        source.write_text(source.read_text().replace("orion", "rigel"))
        with pytest.raises(
            NativeSourceDriftError, match="source index drifted"
        ) as error:
            native.render("orion anchor", [candidate["id"]])
        assert error.value.paths == ("engine.py",)
        assert native.last_response["source_drift"]
        assert native.last_response["emitted"] == [] and native.last_response[
            "omitted_ids"
        ] == [candidate["id"]]
        assert "orion" not in native.last_response["packet"]
        assert native.index_revision == revision
        assert native.retrieve("rigel") == []


def test_foreign_ids_and_scopes_fail_closed_without_poisoning_process(
    native_binary, source_repo, tmp_path
):
    other = source_repo / "second"
    other.mkdir()
    (other / "other.py").write_text("orion = 'foreign'\n")
    with (
        NativeEvidence(native_binary, source_repo) as first,
        NativeEvidence(native_binary, other) as second,
    ):
        candidate = second.retrieve("orion")[0]
        with pytest.raises(NativeEvidenceError, match="unknown or foreign"):
            first.render("orion", [candidate["id"]])
        assert first.retrieve("orion")
        with pytest.raises(NativeEvidenceError, match="foreign repository"):
            # Public operations always use the constructor's scope. Verify the
            # native boundary separately by using the established raw pipe.
            assert first._process.stdin is not None
            first._process.stdin.write(
                json.dumps(
                    {"op": "retrieve", "query": "orion", "repo_scope": str(other)}
                ).encode()
                + b"\n"
            )
            first._process.stdin.flush()
            response = first._read_response()
            raise NativeEvidenceError(response["error"])
        assert first.retrieve("orion")


def test_malformed_json_and_oversized_line_do_not_poison_next_command(
    native_binary, source_repo
):
    with NativeEvidence(native_binary, source_repo) as native:
        assert native._process.stdin is not None
        for invalid in (b'{"op":"retrieve",oops}', b"x" * 70000):
            native._process.stdin.write(invalid + b"\n")
            native._process.stdin.flush()
            assert "error" in native._read_response()
            assert native.retrieve("orion")


def test_whole_records_and_history_correction_group(native_binary, tmp_path):
    memory = tmp_path / ".agents/memory"
    memory.mkdir(parents=True)
    (memory / "core_memory.md").write_text(
        "## Current direction\n- Memory-id: current-direction\n"
        "- Temporal-status: active\n"
        "- Supersedes: old-direction\n- Summary: orion must preserve all records.\n"
        "- Constraint: do not remove user data.\n"
    )
    (memory / "archival_memory.md").write_text(
        "## Former direction\n- Memory-id: old-direction\n"
        "- Temporal-status: superseded\n"
        "- Replacement-id: current-direction\n- Summary: orion obsolete instruction.\n"
    )
    with NativeEvidence(native_binary, tmp_path) as native:
        current = native.retrieve("orion", tier="all")
        assert {item.get("record_id") for item in current} == {"current-direction"}
        old = native.retrieve("orion history", tier="all")
        selected = [
            item["id"] for item in old if item.get("record_id") == "old-direction"
        ]
        assert selected
        result = native.render("orion history", selected, max_lines=40)
        assert len(result["emitted"]) == 2
        assert (
            "obsolete instruction" in result["packet"]
            and "do not remove user data" in result["packet"]
        )
        reduced = native.render("orion history", selected, max_lines=2)
        assert all(item["representation"] == "pointer" for item in reduced["emitted"])
        assert all(not item["line_numbers"] for item in reduced["emitted"])
        assert "obsolete instruction" not in reduced["packet"]


def test_hard_packet_bounds_do_not_report_selected_as_emitted(
    native_binary, source_repo
):
    with NativeEvidence(native_binary, source_repo) as native:
        candidates = native.retrieve("orion anchor", limit=24)
        ids = [item["id"] for item in candidates]
        result = native.render("orion anchor", ids, max_bytes=96, max_lines=1)
        assert result["packet_bytes"] <= 96
        assert not result["emitted"] and result["omitted_ids"] == ids
        with pytest.raises(NativeEvidenceError):
            native.retrieve("orion", limit=25)
        with pytest.raises(NativeEvidenceError):
            native.render("orion", ids, max_bytes=49153)
        assert native.retrieve("orion")


def test_symlink_sources_hidden_receipts_and_foreign_paths_are_not_retrieved(
    native_binary, source_repo, tmp_path_factory
):
    outside = tmp_path_factory.mktemp("foreign-source") / "private.py"
    outside.write_text("foreign_unique_marker = 42\n")
    (source_repo / "link.py").symlink_to(outside)
    receipt = source_repo / ".codex/receipt.py"
    receipt.parent.mkdir()
    receipt.write_text("hidden_receipt_marker = 42\n")
    with NativeEvidence(native_binary, source_repo) as native:
        assert not native.retrieve("foreign_unique_marker")
        assert not native.retrieve("hidden_receipt_marker")
        assert not native.retrieve(str(outside))


def test_python_provider_rejects_legacy_generated_controller_candidate(
    source_repo, monkeypatch
):
    from anisguard.controller.context_controller_native import (
        _is_generated_controller_source,
    )

    native = NativeEvidence.__new__(NativeEvidence)
    native.repo = source_repo
    monkeypatch.setattr(
        native,
        "_request",
        lambda *_args, **_kwargs: {
            "candidates": [
                {
                    "id": "legacy-capture",
                    "path": (
                        ".agents/experimental-controller/learning/episodes/old.json"
                    ),
                }
            ]
        },
    )
    assert _is_generated_controller_source(
        ".agents/experimental-controller/learning/episodes/old.json"
    )
    assert not _is_generated_controller_source(".agents/experimental-controller.py")
    with pytest.raises(NativeEvidenceError, match="generated experimental-controller"):
        native.retrieve("legacy capture")


def test_selected_ids_retain_runtime_and_correction_despite_query_path(
    native_binary, source_repo
):
    (source_repo / "runtime.md").write_text(
        "# Current runtime\norion runtime unavailable, pending owner acceptance.\n"
    )
    with NativeEvidence(native_binary, source_repo) as native:
        source = native.retrieve("engine.py:10")[0]
        runtime = native.retrieve("runtime.md")[0]
        result = native.render(
            "Explain orion in engine.py", [source["id"], runtime["id"]]
        )
        assert {item["id"] for item in result["emitted"]} == {
            source["id"],
            runtime["id"],
        }
        assert "pending owner acceptance" in result["packet"]
        assert not result["omitted_ids"]


@pytest.mark.parametrize("replacement", ["symlink", "directory"])
def test_root_identity_cannot_move_or_rebind(native_binary, tmp_path, replacement):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "source.py").write_text("orion = 'pending acceptance'\n")
    with NativeEvidence(native_binary, repo) as native:
        candidate = native.retrieve("orion")[0]
        moved = tmp_path / "moved"
        repo.rename(moved)
        if replacement == "symlink":
            repo.symlink_to(moved, target_is_directory=True)
        else:
            repo.mkdir()
            (repo / "source.py").write_bytes((moved / "source.py").read_bytes())
        with pytest.raises(NativeEvidenceError, match="root identity changed"):
            native.render("orion", [candidate["id"]])
        with pytest.raises(NativeEvidenceError, match="root identity changed"):
            native.retrieve("orion")


@pytest.fixture(scope="session")
def native_bounds_probe(tmp_path_factory):
    configured = os.environ.get("ANISGUARD_NATIVE_BOUNDS_PROBE")
    if configured:
        return Path(configured).resolve(strict=True)
    directory = tmp_path_factory.mktemp("native-bound-probe")
    source = directory / "probe.cpp"
    source.write_text(
        "#define GEM_CORE_TEST\n#include "
        + json.dumps(str(REPO / "gem-core.cpp"))
        + "\n"
        + r"""
int main(int argc, char** argv) {
    if (argc == 2 && std::string(argv[1]) == "--sha") {
        const std::map<size_t, std::string> known{
            {0,
             "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"},
            {1,
             "ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb"},
            {55,
             "9f4390f8d30c2dd92ec9f095b65e2b9ae9b0a925a5258e241c9f1e910f734318"},
            {56,
             "b35439a4ac6f0948b6d6f9e3c6af0f5f590ce20f1bde7090ef7970686ec6738a"},
            {63,
             "7d3e74a05d7db15bce4ad9ec0658ea98e3f06eeecf16b4c6fff2da457ddc2f34"},
            {64,
             "ffe054fe7ae0cb6dc65c3af9b61d5209f439851db43d0ba5997337df154668eb"},
            {65,
             "635361c48bb9eab14198e76ea8ab7f1a41685d6ad62aa9146d301d4f17eb0ae0"},
            {1048576,
             "9bc1b2a288b26af7257a36277ae3816a7d4f16e89c1e7e77d0a5c48bad62b360"}
        };
        for (const auto& row : known)
            if (sha256Hex(std::string(row.first, 'a')) != row.second) return 4;
        std::cout << "SHA256 padding and large-message vectors passed\n";
        return 0;
    }
    if (argc == 1) {
        IndexData index;
        index.avgDocLen = 37.25;
        const std::vector<std::string> terms{"alpha", "beta", "repeat", "zero"};
        for (size_t n = 0; n < terms.size(); ++n) index.idf[terms[n]] = n * 0.3125;
        for (size_t n = 0; n < 64; ++n) {
            Chunk chunk;
            chunk.filePath = "example.py";
            for (size_t j = 0; j < n * 7; ++j)
                chunk.tokens.push_back(terms[(j + n) % terms.size()]);
            for (const auto& term : terms) {
                if (std::find(chunk.tokens.begin(), chunk.tokens.end(), term) !=
                    chunk.tokens.end())
                    index.invertedIndex[term].push_back(n);
            }
            index.chunks.push_back(std::move(chunk));
        }
        for (const std::string& query : {"", "missing", "alpha",
                 "repeat beta alpha repeat missing zero", "beta beta beta alpha"}) {
            const auto tokens = tokenize(query);
            ExperimentalBM25Query prepared(tokens, index);
            for (const auto& chunk : index.chunks) {
                if (prepared.score(chunk, index) !=
                    calculateBM25(tokens, chunk, index)) return 2;
            }
            if (rankChunks(index, query, "all", false, false) !=
                rankChunks(index, query, "all", false, true)) return 3;
        }
        std::cout << "exact experimental BM25 parity\n";
        return 0;
    }
    std::string text, metadata;
    const bool captured = captureIndexedSource(
        argv[1], text, metadata, std::stoull(argv[2]));
    const ExperimentalIndexLimits limits{
        std::stoull(argv[4]), std::stoull(argv[3]), std::stoull(argv[2])};
    bool built = false;
    auto* previous = std::cout.rdbuf(std::cerr.rdbuf());
    try {
        const LegacyHebbianGraph empty;
        buildIndex({fs::path(argv[1]).parent_path().string()}, &empty, &limits);
        built = true;
    } catch (const std::exception&) {}
    std::cout.rdbuf(previous);
    std::cout << "{\"capture\":" << (captured ? "true" : "false")
        << ",\"captured_bytes\":" << text.size()
        << ",\"build\":" << (built ? "true" : "false") << "}\n";
}
"""
    )
    binary = directory / "probe"
    subprocess.run(
        ["g++", "-std=c++17", "-O0", str(source), "-o", str(binary)], check=True
    )
    return binary


def test_experimental_query_frequency_reuse_preserves_exact_bm25(native_bounds_probe):
    result = subprocess.run(
        [str(native_bounds_probe)], check=True, capture_output=True, text=True
    )
    assert result.stdout.strip() == "exact experimental BM25 parity"


def test_native_sha256_padding_boundaries_and_large_input(native_bounds_probe):
    result = subprocess.run(
        [str(native_bounds_probe), "--sha"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == "SHA256 padding and large-message vectors passed"


def test_capture_and_actual_build_enforce_bounds_without_preflight(
    native_bounds_probe, tmp_path
):
    source = tmp_path / "one.py"
    source.write_bytes(b"abc")
    (tmp_path / "two.py").write_bytes(b"defg")

    def probe(per_file, total, files):
        result = subprocess.run(
            [
                str(native_bounds_probe),
                str(source),
                str(per_file),
                str(total),
                str(files),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        return json.loads(result.stdout)

    # This calls bounded capture and buildIndex directly, bypassing CLI preflight.
    assert probe(4, 7, 2)["build"]
    assert not probe(4, 6, 2)["build"]
    assert not probe(4, 7, 1)["build"]
    assert not probe(3, 7, 2)["build"]
    assert probe(2, 7, 2) == {"capture": False, "captured_bytes": 0, "build": False}
    assert probe(0, 7, 2)["capture"]  # ordinary capture keeps its default behavior


def test_source_built_probes_reuse_chunks_and_refuse_restamped_memory_changes(
    native_binary, source_repo
):
    from anisguard.controller.context_controller_native import NativeSourceDriftError

    memory = source_repo / ".agents" / "memory" / "core_memory.md"
    memory.parent.mkdir(parents=True)
    memory.write_text(
        "# Core Memory\n\n## Old direction\n- Memory-id: old-direction\n"
        "- Summary: quartz beacon obsolete command.\n- Temporal-status: active\n\n"
        "## Current correction\n- Memory-id: current-direction\n"
        "- Summary: quartz beacon preserve approved behavior.\n"
        "- Supersedes: old-direction\n- Temporal-status: active\n"
    )
    original = memory.stat()
    with NativeEvidence(native_binary, source_repo) as native:
        source_candidates = native.retrieve("orion anchor", tier="source")
        assert source_candidates
        assert all(
            "/.agents/memory/" not in item.get("path", "") for item in source_candidates
        )
        assert (
            native.last_response["counters"][
                "candidate_collection_memory_lifecycle_builds"
            ]
            == 0
        )

        for query in ("quartz beacon", "quartz approved behavior"):
            candidates = native.retrieve(query, tier="all")
            ids = {item.get("record_id") for item in candidates}
            assert "current-direction" in ids and "old-direction" not in ids
            counters = native.last_response["counters"]
            assert counters["authoritative_source_reuses"] > 0
            assert counters["authoritative_source_parses"] == 0
            assert counters["candidate_collection_memory_lifecycle_builds"] == 1
            assert all(
                "preserve approved behavior" in item["content"] for item in candidates
            )

        # Same-size writes with restored mtime must still fail the identity check.
        memory.write_text(memory.read_text().replace("approved", "reversed"))
        os.utime(memory, ns=(original.st_atime_ns, original.st_mtime_ns))
        with pytest.raises(NativeSourceDriftError):
            native.retrieve("quartz preserve", tier="all")
        assert "core_memory.md" in native.last_response["source_drift_paths"][0]
        assert native.last_response["candidates"] == []


@pytest.mark.parametrize(
    "strategy,shadow", [("bm25", False), ("dense_spatial", False), ("bm25", True)]
)
def test_required_source_windows_over_pool_return_bounded_partial_chain(
    native_binary, tmp_path, strategy, shadow
):
    paths = [
        tmp_path / name
        for name in ("large_caller.py", "large_callee.py", "large_consumer.py")
    ]
    for path in paths:
        path.write_text(
            "def entry():\n"
            + "".join(
                f"    value_{line} = '{path.stem}_{line}_" + "detail_" * 30 + "'\n"
                for line in range(120)
            )
        )
    plan = {
        "schema_version": 1,
        "strategy": strategy,
        "max_pool": 3,
        "anchors": [
            {
                "path": path.name,
                "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "line_start": 1,
                "line_end": 121,
                "role": role,
                "required": True,
            }
            for path, role in zip(paths, ("active", "callee", "consumer"))
        ],
        "relations": [],
    }
    if shadow:
        plan["shadow_strategy"] = "dense_spatial"
    with NativeEvidence(native_binary, tmp_path) as native:
        result = native.retrieve("no_shared_query_terms", limit=1, source_plan=plan)
        metadata = native.last_source_selection
        assert len(result) == metadata["pool_count"] == metadata["protected_count"] == 3
        assert {item["path"] for item in result} == {path.name for path in paths}
        assert metadata["plan_union_complete"] is False
        omissions = [
            row
            for row in metadata["omissions"]
            if row["reason"] == "required_pool_limit"
        ]
        assert {row["path"] for row in omissions} == {path.name for path in paths}
        assert all(
            row["line_start"] == 1 and row["line_end"] == 121 for row in omissions
        )
        assert set(metadata["protected_ids"]) == {row["id"] for row in result}
        assert metadata["dense_vectors_computed"] == (
            3 if strategy == "dense_spatial" else 0
        )
        assert metadata["shadow_dense_vectors_computed"] == (3 if shadow else 0)
        native.retrieve("no_shared_query_terms", limit=1, source_plan=plan)
        assert native.last_source_selection["cache_hit"] is True
        assert native.last_source_selection["computed_now"] is False
        assert native.last_source_selection["omissions"] == metadata["omissions"]
        # Change only a line outside every issued window in this path.
        assert not any(
            row["path"] == paths[-1].name
            and row["line_start"] <= 121 <= row["line_end"]
            for row in result
        )
        lines = paths[-1].read_text().splitlines(True)
        lines[120] = lines[120].replace("detail_", "changed_")
        paths[-1].write_text("".join(lines))
        with pytest.raises(NativeEvidenceError, match="changed since indexing"):
            native.retrieve("no_shared_query_terms", limit=1, source_plan=plan)


def test_required_pool_cache_retains_completely_unadmitted_source_path(
    native_binary, tmp_path
):
    paths = [tmp_path / name for name in ("active.py", "omitted.py")]
    for path in paths:
        path.write_text("def entry():\n    return 1\n")
    plan = {
        "schema_version": 1,
        "strategy": "bm25",
        "max_pool": 1,
        "anchors": [
            {
                "path": path.name,
                "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "line_start": 1,
                "line_end": 2,
                "role": "active",
                "required": True,
            }
            for path in paths
        ],
        "relations": [],
    }
    with NativeEvidence(native_binary, tmp_path) as native:
        result = native.retrieve("unrelated_query", limit=1, source_plan=plan)
        assert [row["path"] for row in result] == ["active.py"]
        assert {row["path"] for row in native.last_source_selection["omissions"]} == {
            "omitted.py"
        }
        native.retrieve("unrelated_query", limit=1, source_plan=plan)
        assert native.last_source_selection["cache_hit"] is True
        paths[-1].write_text("def entry():\n    return 2\n")
        with pytest.raises(NativeEvidenceError, match="changed since indexing"):
            native.retrieve("unrelated_query", limit=1, source_plan=plan)
