"""Current engineering checks must be observed, scoped, and safely cached."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from anisguard.platform import programme_verification as verification

FORMAT_PATHS = (
    "anisguard/controller/context_controller_intent.py",
    "scripts/export_public_source.py",
    "scripts/generate_capability_docs.py",
    "tests/programme_fixture.py",
    "tests/test_native_runtime_boundaries.py",
    "tests/test_source_export.py",
)
CACHE = ".agents/working/programme-verification-v1.json"


@pytest.fixture
def project(tmp_path):
    repo = tmp_path / "project"
    repo.mkdir()
    for relative in FORMAT_PATHS:
        path = repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("def example():\n    return 1\n", encoding="utf-8")
    (repo / "pyproject.toml").write_text("[tool.ruff]\nline-length = 88\n")
    (repo / "capability_ledger.json").write_text(
        '{"tasks":[{"id":"T801","state":"deferred"}],"accepted":4}\n'
    )
    return repo


@pytest.fixture
def tool(monkeypatch, tmp_path):
    artifacts = {}
    for key, name in (
        ("package", "__init__.py"),
        ("entry", "__main__.py"),
        ("native", "ruff"),
    ):
        path = tmp_path / name
        path.write_bytes(("original " + key).encode())
        artifacts[key] = str(path)
    state = {
        "artifacts": artifacts,
        "version": "ruff 0.14.5\n",
        "format_code": 0,
        "format_output": "6 files already formatted\n",
        "complexity_code": 0,
        "complexity_output": "[]\n",
        "error": None,
        "calls": [],
    }

    def run(argv, cwd):
        state["calls"].append(list(argv))
        if "-c" in argv:
            code, stdout = 0, json.dumps(state["artifacts"])
        elif "--version" in argv:
            code, stdout = 0, state["version"]
        elif "format" in argv:
            code, stdout = state["format_code"], state["format_output"]
        else:
            code, stdout = state["complexity_code"], state["complexity_output"]
        return {
            "returncode": code,
            "stdout": stdout,
            "stderr": "",
            "error": state["error"],
        }

    monkeypatch.setattr(verification, "_run_tool", run)
    return state


def gates(result):
    assert result["scope"] == "engineering_checks_only"
    assert result["schema_version"] == 1
    return {gate["id"]: gate for gate in result["gates"]}


def checker_calls(tool):
    return [
        argv for argv in tool["calls"] if "--version" not in argv and "-c" not in argv
    ]


def test_fixed_scoped_checks_pass_without_mutating_plan(project, tool):
    ledger_before = (project / "capability_ledger.json").read_bytes()
    result = verification.collect_current_verification(project)
    checked = gates(result)
    assert set(checked) == {"step3_format", "step3_exporter_complexity"}
    assert {gate["status"] for gate in checked.values()} == {"passed"}
    assert all(gate["measured_at"].endswith("Z") for gate in checked.values())
    assert all(len(gate["fingerprint"]) == 64 for gate in checked.values())
    assert not any(gate["cached"] for gate in checked.values())
    assert len(checker_calls(tool)) == 2
    format_call, complexity_call = checker_calls(tool)
    assert all(str(project / path) in format_call for path in FORMAT_PATHS)
    assert str(project / "scripts/export_public_source.py") in complexity_call
    assert "--select" in complexity_call and "C901" in complexity_call
    assert "--isolated" in complexity_call
    assert "--ignore-noqa" in complexity_call
    assert "--no-cache" in format_call and "--no-cache" in complexity_call
    assert (project / "capability_ledger.json").read_bytes() == ledger_before
    assert not (project / ".agents/memory").exists()
    assert result["boundaries"] == {
        "task_acceptance_mutated": False,
        "ledger_mutated": False,
        "memory_mutated": False,
    }


def test_unchanged_inputs_reuse_cache_without_rerunning_checkers(project, tool):
    first = verification.collect_current_verification(project)
    cache_before = (project / CACHE).read_bytes()
    second = verification.collect_current_verification(project)
    assert len(checker_calls(tool)) == 2
    assert all(gate["cached"] for gate in gates(second).values())
    assert second["cache"]["status"] == "hit"
    assert (project / CACHE).read_bytes() == cache_before
    assert [gate["fingerprint"] for gate in first["gates"]] == [
        gate["fingerprint"] for gate in second["gates"]
    ]


@pytest.mark.parametrize("changed", ["source", "config", "version", "verifier"])
def test_bound_input_changes_invalidate_the_appropriate_check(
    project, tool, monkeypatch, tmp_path, changed
):
    verifier_path = tmp_path / "verifier.py"
    verifier_path.write_text("# verifier version one\n")
    monkeypatch.setattr(verification, "_VERIFIER_PATH", verifier_path)
    first = gates(verification.collect_current_verification(project))
    if changed == "source":
        (project / FORMAT_PATHS[-1]).write_text("def altered():\n    return 2\n")
    elif changed == "config":
        (project / "pyproject.toml").write_text("[tool.ruff]\nline-length = 80\n")
    elif changed == "version":
        tool["version"] = "ruff 0.14.6\n"
    else:
        verifier_path.write_text("# verifier version two\n")
    second = gates(verification.collect_current_verification(project))
    assert second["step3_format"]["fingerprint"] != first["step3_format"]["fingerprint"]
    assert not second["step3_format"]["cached"]
    assert second["step3_exporter_complexity"]["cached"] is (changed == "source")
    assert len(checker_calls(tool)) == (3 if changed == "source" else 4)


def test_interpreter_identity_change_invalidates_cache(
    project, tool, monkeypatch, tmp_path
):
    interpreter = tmp_path / "python"
    interpreter.write_bytes(b"interpreter version one")
    interpreter.chmod(0o700)
    monkeypatch.setattr(verification, "_select_python", lambda repo: interpreter)
    verification.collect_current_verification(project)
    interpreter.write_bytes(b"interpreter version two")
    result = verification.collect_current_verification(project)
    assert not any(gate["cached"] for gate in gates(result).values())
    assert len(checker_calls(tool)) == 4


@pytest.mark.parametrize("failure", ["failed", "malformed", "missing", "version"])
def test_tool_failures_cannot_become_a_cached_pass(project, tool, failure):
    verification.collect_current_verification(project)
    (project / FORMAT_PATHS[0]).write_text("def changed():\n    return 3\n")
    if failure == "failed":
        tool.update(format_code=1, format_output="Would reformat: file.py\n")
        expected = "failed"
    elif failure == "malformed":
        tool.update(format_code=0, format_output="not a Ruff result\n")
        expected = "unavailable"
    elif failure == "missing":
        tool["error"] = "executable unavailable"
        expected = "unavailable"
    else:
        tool["version"] = "unrecognized tool version\n"
        expected = "unavailable"
    result = gates(verification.collect_current_verification(project))
    assert result["step3_format"]["status"] == expected
    assert result["step3_format"]["cached"] is False


def test_strict_complexity_findings_are_failed_and_malformed_results_unavailable(
    project, tool
):
    tool.update(
        complexity_code=1,
        complexity_output=json.dumps(
            [
                {
                    "code": "C901",
                    "filename": str(project / FORMAT_PATHS[1]),
                    "message": "`create_export` is too complex (11 > 10)",
                }
            ]
        ),
    )
    first = gates(verification.collect_current_verification(project))
    assert first["step3_exporter_complexity"]["status"] == "failed"
    (project / FORMAT_PATHS[1]).write_text("def replacement():\n    return 4\n")
    tool.update(complexity_code=0, complexity_output="{}")
    second = gates(verification.collect_current_verification(project))
    assert second["step3_exporter_complexity"]["status"] == "unavailable"


def test_missing_project_source_is_unavailable_not_a_stale_pass(project, tool):
    verification.collect_current_verification(project)
    (project / FORMAT_PATHS[-1]).unlink()
    result = gates(verification.collect_current_verification(project))
    assert result["step3_format"]["status"] == "unavailable"
    assert result["step3_format"]["cached"] is False
    assert result["step3_exporter_complexity"]["status"] == "passed"


@pytest.mark.parametrize("location", ["file", "parent", "source"])
def test_symlinks_never_redirect_reads_or_cache_writes(
    project, tool, tmp_path, location
):
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "sentinel"
    sentinel.write_bytes(b"private user content")
    if location == "file":
        cache = project / CACHE
        cache.parent.mkdir(parents=True)
        cache.symlink_to(sentinel)
    elif location == "parent":
        (project / ".agents").symlink_to(outside, target_is_directory=True)
    else:
        source = project / FORMAT_PATHS[-1]
        source.unlink()
        source.symlink_to(sentinel)
    result = gates(verification.collect_current_verification(project))
    assert result["step3_format"]["status"] == "unavailable"
    assert sentinel.read_bytes() == b"private user content"
    assert sorted(path.name for path in outside.iterdir()) == ["sentinel"]


def test_corrupt_cache_is_preserved_and_never_used(project, tool):
    cache = project / CACHE
    cache.parent.mkdir(parents=True)
    cache.write_bytes(b"{broken owner-preserved cache")
    result = verification.collect_current_verification(project)
    assert {gate["status"] for gate in gates(result).values()} == {"unavailable"}
    assert cache.read_bytes() == b"{broken owner-preserved cache"
    assert not checker_calls(tool)


def test_existing_lock_is_preserved_without_competing_checks(project, tool):
    directory = project / ".agents/working"
    directory.mkdir(parents=True)
    lock = directory / ".programme-verification-v1.lock"
    lock.write_bytes(b"another verifier is working")
    result = verification.collect_current_verification(project)
    assert {gate["status"] for gate in gates(result).values()} == {"unavailable"}
    assert lock.read_bytes() == b"another verifier is working"
    assert not checker_calls(tool)


def test_source_race_cannot_publish_a_pass(project, tool, monkeypatch):
    original = verification._run_tool

    def race(argv, cwd):
        result = original(argv, cwd)
        if "format" in argv:
            (project / FORMAT_PATHS[0]).write_text("# changed during verification\n")
        return result

    monkeypatch.setattr(verification, "_run_tool", race)
    result = gates(verification.collect_current_verification(project))
    assert result["step3_format"]["status"] == "unavailable"
    if (project / CACHE).exists():
        stored = json.loads((project / CACHE).read_text())
        assert not any(gate["status"] == "passed" for gate in stored["gates"])


def test_cache_race_preserves_new_preexisting_content(project, tool, monkeypatch):
    original = verification._run_tool
    cache = project / CACHE

    def race(argv, cwd):
        result = original(argv, cwd)
        if "format" in argv:
            cache.write_bytes(b"new concurrent state")
        return result

    monkeypatch.setattr(verification, "_run_tool", race)
    result = gates(verification.collect_current_verification(project))
    assert {gate["status"] for gate in result.values()} == {"unavailable"}
    assert cache.read_bytes() == b"new concurrent state"


def test_same_version_ruff_artifact_replacement_invalidates_cached_pass(project, tool):
    verification.collect_current_verification(project)
    native = Path(tool["artifacts"]["native"])
    native.write_bytes(b"replaced binary with the same advertised version")
    result = verification.collect_current_verification(project)
    assert not any(gate["cached"] for gate in gates(result).values())
    assert len(checker_calls(tool)) == 4


def test_killed_advisory_lock_holder_does_not_leave_a_permanent_block(project, tool):
    directory = project / ".agents/working"
    directory.mkdir(parents=True)
    lock = directory / ".programme-verification-v1.lock"
    code = (
        "import fcntl,sys,time; "
        "handle=open(sys.argv[1], 'a+b'); "
        "fcntl.flock(handle.fileno(), fcntl.LOCK_EX); "
        "print('locked', flush=True); time.sleep(30)"
    )
    holder = subprocess.Popen(
        [sys.executable, "-c", code, str(lock)],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "locked"
        blocked = verification.collect_current_verification(project)
        assert {gate["status"] for gate in gates(blocked).values()} == {"unavailable"}
        assert not checker_calls(tool)
    finally:
        holder.kill()
        holder.wait(timeout=3)
        holder.stdout.close()
    recovered = verification.collect_current_verification(project)
    assert {gate["status"] for gate in gates(recovered).values()} == {"passed"}
    assert lock.is_file() and lock.read_bytes() == b""


def test_untracked_inherited_ruff_configuration_is_refused(project, tool, tmp_path):
    verification.collect_current_verification(project)
    inherited = tmp_path / "other-project.toml"
    inherited.write_text("[tool.ruff]\nline-length = 120\n")
    (project / "pyproject.toml").write_text(f'[tool.ruff]\nextend = "{inherited}"\n')
    result = verification.collect_current_verification(project)
    assert {gate["status"] for gate in gates(result).values()} == {"unavailable"}
    assert len(checker_calls(tool)) == 2


@pytest.mark.parametrize("configuration", ['tool = "bad"\n', '[tool]\nruff = "bad"\n'])
def test_valid_toml_with_invalid_ruff_table_shapes_is_unavailable(
    project, tool, configuration
):
    (project / "pyproject.toml").write_text(configuration)
    result = verification.collect_current_verification(project)
    assert {gate["status"] for gate in gates(result).values()} == {"unavailable"}
    assert not checker_calls(tool)


def test_public_interface_rejects_arbitrary_gate_and_command_selection(project):
    with pytest.raises(TypeError):
        verification.collect_current_verification(project, gates=["custom"])
    with pytest.raises(TypeError):
        verification.collect_current_verification(
            project, command=["touch", "anything"]
        )


def test_subprocess_deadline_and_output_are_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(verification, "_TOOL_TIMEOUT_SECONDS", 0.05)
    timeout = verification._run_tool(
        [sys.executable, "-c", "import time; time.sleep(3)"], tmp_path
    )
    assert timeout["error"] == "timeout"
    monkeypatch.setattr(verification, "_TOOL_TIMEOUT_SECONDS", 3)
    monkeypatch.setattr(verification, "_MAX_TOOL_OUTPUT", 256)
    overflow = verification._run_tool(
        [sys.executable, "-c", "print('x' * 100000)"], tmp_path
    )
    assert overflow["error"] == "output_limit"


def test_real_ruff_observes_a_formatter_failure_and_complexity_boundary(project):
    result = verification.collect_current_verification(project)
    if all(gate["status"] == "unavailable" for gate in result["gates"]):
        pytest.skip("Ruff is unavailable in this test interpreter")
    assert {gate["status"] for gate in gates(result).values()} == {"passed"}
    (project / FORMAT_PATHS[0]).write_text("x=1\n")
    exporter = project / FORMAT_PATHS[1]
    exporter.write_text(
        "def complex_value(value):  # noqa: C901\n"
        + "".join(f"    if value == {i}:\n        return {i}\n" for i in range(11))
        + "    return None\n"
    )
    measured = gates(verification.collect_current_verification(project))
    assert measured["step3_format"]["status"] == "failed"
    assert measured["step3_exporter_complexity"]["status"] == "failed"
