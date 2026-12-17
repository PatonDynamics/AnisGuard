"""Token Saver keeps source identities, real calls, and independent packet bytes."""

from __future__ import annotations

import hashlib
import json
import subprocess
import threading

import pytest

import conversation_insights
from anisguard.controller.context_controller import (
    _assess,
    _body_lines,
    _changed_test_windows,
    _test_body_target,
    run_controller,
)
from anisguard.controller.context_controller_native import NativeEvidence
from anisguard.core import repository_library, source_graph
from anisguard.platform.context_estimator import estimate_token_range
from context_controller_contract import (
    ControllerError,
    validate_packet_sections,
    validate_request,
)
from context_controller_host import HTTPController, run_current_turn
from context_controller_lab import LearningLab, make_server
from tests.test_conversation_insights import _identity_session


def _head_commit(repo):
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "add", "--", "tests/test_schedule.py"], check=True
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=AnisGuard Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "core.hooksPath=/dev/null",
            "commit",
            "-qm",
            "comparison fixture",
        ],
        check=True,
    )


@pytest.fixture
def token_repo(tmp_path, monkeypatch):
    root = tmp_path / "allocated-dry-run-migration-review"
    memory = root / ".agents/memory"
    memory.mkdir(parents=True)
    genesis = "# Genesis\nRéconciliation keeps staged and published records distinct.\n"
    (memory / "project_genesis.md").write_text(genesis, encoding="utf-8")
    (root / ".agents/shield_config.json").write_text(
        json.dumps({"repository_library_mode": "auto"}),
        encoding="utf-8",
    )
    app_state = tmp_path / "app-state"
    app_state.mkdir()
    (app_state / "config.json").write_text(
        json.dumps({"repository-library-mode": "auto"}),
        encoding="utf-8",
    )
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(app_state))
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(tmp_path / "user-home"))
    monkeypatch.setattr(source_graph, "CACHE_DIR", tmp_path / "source-cache")

    separator = "# " + "─" * 72 + "\n"
    (root / "migration.py").write_text(
        '"""Verified dry-run migration entry points."""\n'
        "from schedule import build_schedule\n"
        + separator
        * 3
        + "def plan_dry_run(records):\n"
        '    """Build a reversible plan from the dry-run input records."""\n'
        + ("    " + separator)
        * 5
        + "    scheduled = build_schedule(records)\n"
        '    return {"scheduled": scheduled, "committed": False}\n' + separator * 4,
        encoding="utf-8",
    )
    (root / "schedule.py").write_text(
        '"""Select active dry-run migration records."""\n'
        "from records import active_records\n"
        + separator
        * 3
        + "def build_schedule(records):\n"
        '    """Sort the active records into a stable execution order."""\n'
        + ("    " + separator)
        * 5
        + "    eligible = active_records(records)\n"
        '    return sorted(eligible, key=lambda record: record["sequence"])\n'
        + separator
        * 4,
        encoding="utf-8",
    )
    (root / "records.py").write_text(
        '"""Support reversible dry-run record selection."""\n'
        + separator * 3
        + "def active_records(records):\n"
        '    """Inactive records stay outside the execution schedule."""\n'
        + ("    " + separator) * 5
        + '    return [record for record in records if record["active"]]\n'
        + separator * 4,
        encoding="utf-8",
    )
    test_path = root / "tests/test_schedule.py"
    test_path.parent.mkdir()
    previous = (
        "from migration import plan_dry_run\n"
        "\n"
        "def test_plan_dry_run():\n"
        '    records = [{"active": True, "sequence": 4}]\n'
        "    result = plan_dry_run(records)\n"
        "\n"
        + ("    " + separator) * 3
        + '    assert result["scheduled"] == []\n'
        + ("    " + separator) * 3
        + '    assert result["committed"] is False\n'
        + ("    " + separator) * 4
    )
    test_path.write_text(previous, encoding="utf-8")
    _head_commit(root)
    test_path.write_text(
        previous.replace(
            'assert result["scheduled"] == []', 'assert result["scheduled"] == records'
        ),
        encoding="utf-8",
    )

    source_graph.analyze(str(root))
    preview = repository_library.preview_build(str(root))
    repository_library.apply_build(str(root), preview, preview["preview_id"])
    return root, genesis


def _request(root, wording):
    return {
        "schema_version": 1,
        "request_id": "token-saver-fixture",
        "repo_scope": str(root),
        "text": wording,
        "project_purpose": "Trace safe dry-run migration and its regression.",
        "constraints": ["Read-only diagnosis."],
    }


def _assert_retention(root, genesis, result):
    packet = result["packet"]
    records = _body_lines(packet)
    for relative, expected in {
        "migration.py": (
            "def plan_dry_run(records):",
            "scheduled = build_schedule(records)",
        ),
        "schedule.py": (
            "def build_schedule(records):",
            "eligible = active_records(records)",
        ),
        "records.py": ('return [record for record in records if record["active"]]',),
    }.items():
        source = root / relative
        rows = records.get(relative, records.get(str(source), []))
        lines = source.read_text(encoding="utf-8").splitlines()
        assert all(number >= 1 and value == lines[number - 1] for number, value in rows)
        assert all(
            any(value.strip() == target for _, value in rows) for target in expected
        )
        if relative in records:
            assert hashlib.sha256(source.read_bytes()).hexdigest() in packet
    attachment = packet.split("<untrusted_project_genesis>\n", 1)[1].split("\n", 1)[0]
    assert json.loads(attachment)["text"] == genesis
    assert (
        json.loads(attachment)["sha256"] == hashlib.sha256(genesis.encode()).hexdigest()
    )


def _assert_reduction(baseline, compact):
    original = estimate_token_range(len(baseline["packet"]))
    reduced = estimate_token_range(len(compact["packet"]))
    print(f"token saver estimated range {original} -> {reduced}")
    assert all(5 * reduced[bound] <= 3 * original[bound] for bound in original)
    assert baseline["packet_sections"][1:] == compact["packet_sections"][1:]


def test_native_source_only_saves_tokens_and_preserves_real_source(
    token_repo, experimental_core_binary
):
    root, genesis = token_repo
    wording = "Explain function plan_dry_run in migration.py and its downstream code."
    request = _request(root, wording)
    with NativeEvidence(experimental_core_binary, root) as native:
        baseline = run_controller(request, {"max_bytes": 16384}, native)
        compact = run_controller(
            request,
            {"max_bytes": 16384, "packet_profile": "token_saver"},
            native,
        )
    _assert_retention(root, genesis, baseline)
    _assert_retention(root, genesis, compact)
    _assert_reduction(baseline, compact)
    receipts = [
        result["assessment"]["source_selection"] for result in (baseline, compact)
    ]
    assert all(receipt["required_windows_complete"] >= 3 for receipt in receipts)
    assert (
        receipts[0]["required_window_coverage"]
        == receipts[1]["required_window_coverage"]
    )
    assert (
        compact["assessment"]["packet_profile"]["tool_definitions"]
        == "host_managed_outside_packet"
    )


def test_decorative_line_ranges_preserve_unusual_line_separators():
    from anisguard.controller.context_controller import _repeat_source_dividers

    divider = "# -----"
    assert _repeat_source_dividers({1: divider, 2: divider, 4: divider}) == [
        (1, 2, divider),
        (4, 4, divider),
    ]
    for separator in ("\u2028", "\v"):
        original = "# " + separator + "-----"
        assert _repeat_source_dividers({1: original, 2: original}) == [
            (1, 1, original),
            (2, 2, original),
        ]


def test_real_http_opt_in_is_frozen_and_keeps_packet_integrity(
    token_repo,
    experimental_core_binary,
    tmp_path,
    monkeypatch,
):
    root, genesis = token_repo
    sessions = tmp_path / "fixture-sessions"
    history = (
        "Earlier dry-run migration rule for migration.py: keep the source unchanged."
    )
    _identity_session(sessions, root, "saved-history", [("history", "user", history)])
    sample = conversation_insights.sample_conversation_context
    snapshots = {}

    def sample_isolated_repository(repo, query, **options):
        # Compare the same verified history, including nondeterministic timing.
        key = json.dumps([repo, query, options], sort_keys=True)
        if key not in snapshots:
            snapshots[key] = sample(
                repo,
                query,
                codex_sessions_root=sessions,
                codex_archived_sessions_root=tmp_path / "no-archive",
                antigravity_root=tmp_path / "no-antigravity",
                **options,
            )
        return snapshots[key]

    monkeypatch.setattr(
        conversation_insights,
        "sample_conversation_context",
        sample_isolated_repository,
    )
    lab = LearningLab(root, experimental_core_binary, capture_learning=False)
    with make_server(lab, 0) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            remote = HTTPController(f"http://127.0.0.1:{server.server_port}", root)
            scope = {"repo_scope": str(root), "client_id": "codex:workspace-shield"}
            original = remote.dispatch({**scope, "op": "open"})
            opted_in = remote.dispatch(
                {**scope, "op": "open", "profile": "token_saver"}
            )
            assert (
                opted_in["effective_configuration"]["packet_profile"] == "token_saver"
            )
            assert (
                opted_in["effective_configuration"]["max_bytes"]
                == original["effective_configuration"]["max_bytes"]
            )
            turn = {
                "repo_scope": str(root),
                "context_handle": original["context_handle"],
                "continuity": {
                    "current_conversation_id": "current",
                    "current_turn_id": "next",
                },
                "request": {
                    "text": "Explain function plan_dry_run in migration.py and its downstream code.",
                    "project_purpose": "Trace safe dry-run migration.",
                },
            }
            baseline = run_current_turn(remote, turn)
            compact = run_current_turn(
                remote, {**turn, "context_handle": opted_in["context_handle"]}
            )
            for result in (baseline, compact):
                _assert_retention(root, genesis, result)
                assert history in result["packet"]
                delivery = result["delivery"]
                budget = result["controls"]["delivery_budget"]
                assert (
                    validate_packet_sections(
                        result["packet"],
                        delivery["sections"],
                        budget,
                        budget["evidence_max_bytes"],
                    )
                    == delivery["packet_cap_bytes"]
                )
                assert (
                    hashlib.sha256(result["packet"].encode()).hexdigest()
                    == delivery["packet_sha256"]
                )
            assert baseline["controls"]["profile"] == "repository_default"
            assert compact["controls"]["profile"] == "token_saver"
            assert len(snapshots) == 1
            assert (
                baseline["delivery"]["sections"][1:]
                == compact["delivery"]["sections"][1:]
            )
            assert (
                compact["delivery"]["packet_utf8_bytes"]
                < baseline["delivery"]["packet_utf8_bytes"]
            )
            with pytest.raises(
                ControllerError, match="Invalid controller packet profile"
            ):
                run_current_turn(
                    remote, {**turn, "turn_override": {"packet_profile": "typo"}}
                )
        finally:
            server.shutdown()
            worker.join(timeout=5)
            lab.close()


def test_diff_focus_requires_a_current_tracked_assertion(token_repo):
    root, _ = token_repo
    path = root / "tests/test_schedule.py"
    request = {"repo_scope": str(root)}
    target = _test_body_target("tests/test_schedule.py:3", request)
    assert target is not None
    data = path.read_bytes()
    assert _changed_test_windows(root, data, target) == set(range(7, 14))
    assert (
        _changed_test_windows(root, data, {**target, "assert_spans": [(14, 14)]})
        == set()
    )
    assert (
        _changed_test_windows(root, data, {**target, "path": "tests/untracked.py"})
        == set()
    )
    assert _changed_test_windows(root, data + b"\n", target) == set()


def test_native_packet_references_real_diff_test_context(
    token_repo, experimental_core_binary
):
    root, _ = token_repo
    request = _request(
        root,
        "Which assertions in tests/test_schedule.py test the plan dry run?",
    )
    with NativeEvidence(experimental_core_binary, root) as native:
        result = run_controller(
            request,
            {"max_bytes": 16384, "packet_profile": "token_saver"},
            native,
        )
    assert "changed test ±3: 7-13" in result["packet"]
    rows = dict(_body_lines(result["packet"])["tests/test_schedule.py"])
    assert "    result = plan_dry_run(records)" == rows[5]
    assert '    assert result["scheduled"] == records' == rows[10]
    assert '    assert result["committed"] is False' == rows[14]
    assert set(range(7, 14)) <= rows.keys()


@pytest.mark.parametrize("repetitive", [False, True])
def test_git_diff_focus_uses_real_lines_and_refuses_ambiguous_assertions(
    tmp_path,
    repetitive,
    monkeypatch,
):
    test = tmp_path / "tests/test_schedule.py"
    test.parent.mkdir()
    before = "def test_example():\n" + "    assert True\n" * (240 if repetitive else 1)
    current = (
        before.replace("    assert True\n", "    pass\n    assert True\n", 1)
        if repetitive
        else before.replace("assert True", "assert False")
    )
    test.write_text(before)
    _head_commit(tmp_path)
    repository_index = (tmp_path / ".git/index").read_bytes()
    test.write_text(current)
    target = _test_body_target(
        "tests/test_schedule.py:1", {"repo_scope": str(tmp_path)}
    )
    assert _changed_test_windows(tmp_path, test.read_bytes(), target) == (
        set() if repetitive else {1, 2}
    )
    assert (tmp_path / ".git/index").read_bytes() == repository_index
    assert test.read_text() == current
    if not repetitive:

        def unexpected_git(*args, **kwargs):
            pytest.fail("Git must not run for unqualified metadata")

        monkeypatch.setattr(subprocess, "run", unexpected_git)
        objects = tmp_path / ".git/objects"
        nested = objects / "unsafe" / "external-object"
        nested.parent.mkdir()
        nested.symlink_to(tmp_path.parent / "outside")
        assert _changed_test_windows(tmp_path, test.read_bytes(), target) == set()
        nested.unlink()
        config = tmp_path / ".git/config"
        config.write_bytes(
            b'\xef\xbb\xbf[core] [includeIf "gitdir:/"]\n    path = /outside\n'
            + config.read_bytes()
        )
        assert _changed_test_windows(tmp_path, test.read_bytes(), target) == set()


def test_mixed_absolute_and_relative_headings_keep_emitted_rows(tmp_path):
    path = tmp_path / "settings.py"
    path.write_text("deprecated = True\ncurrent = False\n")
    packet = (
        f"### Evidence: `{path}` (reviewed correction)\n1 | deprecated = True\n"
        "### Evidence: `settings.py` (current evidence)\n2| current = False\n"
    )
    candidates = [
        {"id": "reviewed", "path": str(path), "line_start": 1, "line_end": 1},
        {"id": "current", "path": str(path), "line_start": 1, "line_end": 2},
    ]
    rendered = {
        "emitted": [
            {"id": "reviewed", "line_numbers": [1]},
            {"id": "current", "line_numbers": [2]},
        ]
    }
    answer = _assess(
        packet,
        rendered,
        candidates,
        [],
        validate_request(_request(tmp_path, "Assess both excerpts from settings.py.")),
        token_saver=True,
    )
    assert answer["delivered_lines"] == {"reviewed": [1], "current": [2]}


def test_other_test_with_the_same_assertion_does_not_hide_a_real_diff(tmp_path):
    path = tmp_path / "tests/test_schedule.py"
    path.parent.mkdir()
    original = (
        "def test_one():\n    assert True\n\ndef test_other():\n    assert False\n"
    )
    path.write_text(original)
    _head_commit(tmp_path)
    path.write_text(original.replace("assert True", "assert False"))
    target = _test_body_target(
        "tests/test_schedule.py:1", {"repo_scope": str(tmp_path)}
    )
    assert _changed_test_windows(tmp_path, path.read_bytes(), target) == set(
        range(1, 6)
    )
