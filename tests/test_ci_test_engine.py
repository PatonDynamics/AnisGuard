"""Provenance checks for the shared CI controller test engine."""

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import ci_test_engine


def prepared_artifacts(tmp_path):
    source = tmp_path / "gem-core.cpp"
    source.write_text('#include "contract.hpp"\nsource bytes\n', encoding="utf-8")
    (tmp_path / "contract.hpp").write_text("header bytes\n", encoding="utf-8")
    binary = tmp_path / ci_test_engine.BINARY_NAME
    binary.write_bytes(b"test executable bytes\n")
    binary.chmod(0o755)
    manifest = tmp_path / ci_test_engine.MANIFEST_NAME
    record = ci_test_engine.build_manifest(source, binary, sys.executable)
    ci_test_engine.write_manifest(manifest, record)
    return source, binary, manifest


def test_ci_test_engine_manifest_accepts_exact_source_and_binary(tmp_path):
    source, binary, manifest = prepared_artifacts(tmp_path)

    result = ci_test_engine.verify(source, binary, sys.executable, manifest)

    assert all(result["verified"].values())


def test_ci_test_engine_manifest_rejects_changed_source(tmp_path):
    source, binary, manifest = prepared_artifacts(tmp_path)
    source.write_text("changed source\n", encoding="utf-8")

    with pytest.raises(ValueError, match="source_sha256"):
        ci_test_engine.verify(source, binary, sys.executable, manifest)


def test_ci_test_engine_manifest_rejects_changed_binary(tmp_path):
    source, binary, manifest = prepared_artifacts(tmp_path)
    binary.write_bytes(b"changed executable bytes\n")

    with pytest.raises(ValueError, match="binary_sha256"):
        ci_test_engine.verify(source, binary, sys.executable, manifest)


def test_ci_test_engine_manifest_rejects_changed_header(tmp_path):
    source, binary, manifest = prepared_artifacts(tmp_path)
    (tmp_path / "contract.hpp").write_text("changed header\n", encoding="utf-8")
    with pytest.raises(ValueError, match="source_headers_sha256"):
        ci_test_engine.verify(source, binary, sys.executable, manifest)


def test_stage_runtime_publishes_verified_bytes_and_receipt(tmp_path):
    source, binary, manifest = prepared_artifacts(tmp_path)
    before = binary.read_bytes()
    result = ci_test_engine.stage_runtime(source, binary, sys.executable, manifest)
    target = tmp_path / ci_test_engine.RUNTIME_NAME
    assert result["status"] == "published"
    assert target.read_bytes() == before
    assert os.access(target, os.X_OK)
    receipt = json.loads(Path(result["receipt"]).read_text())
    assert receipt["status"] == "published"
    assert receipt["target_sha256"] == ci_test_engine.sha256(target)
    assert receipt["manifest_sha256"] == ci_test_engine.sha256(manifest)
    assert Path(receipt["staged_binary"]).read_bytes() == before
    assert target.stat().st_nlink == 1


def test_stage_runtime_preserves_existing_executable(tmp_path):
    source, binary, manifest = prepared_artifacts(tmp_path)
    target = tmp_path / ci_test_engine.RUNTIME_NAME
    target.write_bytes(b"existing installed runtime\n")
    target.chmod(0o755)
    before = target.stat()
    result = ci_test_engine.stage_runtime(source, binary, sys.executable, manifest)
    assert result["status"] == "existing_runtime_preserved"
    assert target.read_bytes() == b"existing installed runtime\n"
    assert target.stat().st_ino == before.st_ino
    assert not list(tmp_path.glob(".ci-runtime-stage-*"))


@pytest.mark.parametrize(
    "kind", ["symlink", "dangling_symlink", "directory", "fifo", "non_executable"]
)
def test_stage_runtime_refuses_unsafe_existing_target(tmp_path, kind):
    source, binary, manifest = prepared_artifacts(tmp_path)
    target = tmp_path / ci_test_engine.RUNTIME_NAME
    if kind == "symlink":
        target.symlink_to(binary)
    elif kind == "dangling_symlink":
        target.symlink_to(tmp_path / "absent")
    elif kind == "directory":
        target.mkdir()
    elif kind == "fifo":
        os.mkfifo(target)
    else:
        target.write_bytes(b"not executable")
        target.chmod(0o644)
    with pytest.raises(ValueError, match="runtime"):
        ci_test_engine.stage_runtime(source, binary, sys.executable, manifest)
    assert target.is_symlink() or target.exists()


@pytest.mark.parametrize("change", ["source", "header", "binary", "compiler"])
def test_stage_runtime_refuses_provenance_drift_before_publication(tmp_path, change):
    source, binary, manifest = prepared_artifacts(tmp_path)
    if change == "source":
        source.write_text("changed source\n")
    elif change == "header":
        (tmp_path / "contract.hpp").write_text("changed header\n")
    elif change == "binary":
        binary.write_bytes(b"changed binary\n")
    else:
        record = json.loads(manifest.read_text())
        record["compiler_version"] = "unmatched compiler"
        manifest.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="manifest mismatch"):
        ci_test_engine.stage_runtime(source, binary, sys.executable, manifest)
    assert not (tmp_path / ci_test_engine.RUNTIME_NAME).exists()


def test_stage_runtime_atomic_publication_never_replaces_concurrent_file(
    tmp_path, monkeypatch
):
    source, binary, manifest = prepared_artifacts(tmp_path)
    target = tmp_path / ci_test_engine.RUNTIME_NAME
    link = os.link

    def concurrent_owner_file(staged, destination):
        target.write_bytes(b"concurrent owner file\n")
        return link(staged, destination)

    monkeypatch.setattr(ci_test_engine.os, "link", concurrent_owner_file)
    with pytest.raises(FileExistsError):
        ci_test_engine.stage_runtime(source, binary, sys.executable, manifest)
    assert target.read_bytes() == b"concurrent owner file\n"
    receipts = list(tmp_path.glob(".ci-runtime-stage-*/receipt.json"))
    assert len(receipts) == 1
    assert json.loads(receipts[0].read_text())["status"] == "failed"
    assert (receipts[0].parent / "gem-core").read_bytes() == binary.read_bytes()


def test_stage_runtime_retains_partial_evidence_on_source_drift(tmp_path, monkeypatch):
    source, binary, manifest = prepared_artifacts(tmp_path)
    copyfile = ci_test_engine.shutil.copyfile

    def change_after_copy(original, staged):
        result = copyfile(original, staged)
        source.write_text("concurrent source change\n")
        return result

    monkeypatch.setattr(ci_test_engine.shutil, "copyfile", change_after_copy)
    with pytest.raises(ValueError, match="source_sha256"):
        ci_test_engine.stage_runtime(source, binary, sys.executable, manifest)
    assert not (tmp_path / ci_test_engine.RUNTIME_NAME).exists()
    receipt = next(tmp_path.glob(".ci-runtime-stage-*/receipt.json"))
    assert json.loads(receipt.read_text())["status"] == "failed"
    assert (receipt.parent / "gem-core").read_bytes() == binary.read_bytes()


def test_stage_runtime_retains_changed_published_target_instead_of_cleanup(
    tmp_path, monkeypatch
):
    source, binary, manifest = prepared_artifacts(tmp_path)
    target = tmp_path / ci_test_engine.RUNTIME_NAME
    link = os.link

    def change_after_publication(staged, destination):
        link(staged, destination)
        target.write_bytes(b"concurrent changed published runtime\n")

    monkeypatch.setattr(ci_test_engine.os, "link", change_after_publication)
    with pytest.raises(ValueError, match="published runtime hash"):
        ci_test_engine.stage_runtime(source, binary, sys.executable, manifest)
    assert target.read_bytes() == b"concurrent changed published runtime\n"
    receipt = next(tmp_path.glob(".ci-runtime-stage-*/receipt.json"))
    assert json.loads(receipt.read_text())["status"] == "failed"


def test_manifest_binds_nested_local_header_closure(tmp_path):
    source, binary, manifest = prepared_artifacts(tmp_path)
    (tmp_path / "contract.hpp").write_text('#include "nested.hpp"\n')
    (tmp_path / "nested.hpp").write_text("nested definition\n")
    ci_test_engine.write_manifest(
        manifest, ci_test_engine.build_manifest(source, binary, sys.executable)
    )
    ci_test_engine.verify(source, binary, sys.executable, manifest)
    (tmp_path / "nested.hpp").write_text("changed nested definition\n")
    with pytest.raises(ValueError, match="source_headers_sha256"):
        ci_test_engine.verify(source, binary, sys.executable, manifest)


@pytest.mark.parametrize("unsafe_target", [False, True])
def test_frontend_shell_stages_before_commands_and_refuses_unsafe_runtime(
    tmp_path, unsafe_target
):
    source, binary, _ = prepared_artifacts(tmp_path)
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    actual_scripts = Path(__file__).resolve().parents[1] / "scripts"
    for name in ("ci.sh", "ci_test_engine.py"):
        shutil.copyfile(actual_scripts / name, scripts / name)
    ui = tmp_path / "ui"
    (ui / "vendor/gitdiagram").mkdir(parents=True)
    for rel in (
        "app.js",
        "desktop-diagnostics.js",
        "learning-lab.js",
        "liaison-station.js",
        "memory-bubble-map.js",
        "programme.js",
        "project-flow.js",
        "repository-library.js",
        "repository-onboarding.js",
        "repository-records.js",
        "source-lens-console.js",
        "source-map-public-repository.js",
        "source-map-tool.js",
        "source-map-viewer.js",
        "vendor/gitdiagram/source-map-viewer.js",
    ):
        (ui / rel).write_text('"use strict";\n')
    commands = tmp_path / "frontend-commands.txt"
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    npm = fake_bin / "npm"
    target = tmp_path / ci_test_engine.RUNTIME_NAME
    npm.write_text(
        "#!/bin/sh\n"
        + "test -x "
        + shlex.quote(str(target))
        + " || exit 71\n"
        + "printf '%s\\n' \"$*\" >> "
        + shlex.quote(str(commands))
        + "\n"
    )
    npm.chmod(0o755)
    if unsafe_target:
        owner_file = tmp_path / "owner-file"
        owner_file.write_bytes(b"preserve owner bytes\n")
        target.symlink_to(owner_file)
    env = {
        **os.environ,
        "PATH": str(fake_bin) + os.pathsep + os.environ["PATH"],
        "PYTHON": sys.executable,
        "CXX": sys.executable,
        "ANISGUARD_EXPERIMENTAL_CORE": str(binary),
    }
    result = subprocess.run(
        ["bash", str(scripts / "ci.sh"), "frontend"],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    if unsafe_target:
        assert result.returncode != 0
        assert not commands.exists()
        assert target.is_symlink()
        assert owner_file.read_bytes() == b"preserve owner bytes\n"
    else:
        assert result.returncode == 0, result.stderr
        assert target.read_bytes() == binary.read_bytes()
        assert commands.read_text().splitlines() == [
            "ci",
            "run check:source-map-viewer",
            "run lint",
            "run format:check",
            "audit --audit-level=high",
            "run test:ui",
        ]


def test_real_compiled_engine_is_staged_and_runs_without_second_compile(
    tmp_path, monkeypatch
):
    source = tmp_path / "gem-core.cpp"
    source.write_text(
        '#include "contract.hpp"\nint main() { return fixture_result; }\n'
    )
    (tmp_path / "contract.hpp").write_text("constexpr int fixture_result = 0;\n")
    output = tmp_path / "artifacts"
    actual_run = subprocess.run
    compilations = []

    def capture_compile(command, *args, **kwargs):
        if "-o" in command:
            compilations.append(command)
        return actual_run(command, *args, **kwargs)

    monkeypatch.setattr(ci_test_engine.subprocess, "run", capture_compile)
    ci_test_engine.build(source, output, "g++")
    result = ci_test_engine.stage_runtime(
        source, output / ci_test_engine.BINARY_NAME, "g++"
    )
    actual_run([result["target"]], check=True)
    assert len(compilations) == 1
    receipt = json.loads(Path(result["receipt"]).read_text())
    assert receipt["build_manifest"]["source_headers_sha256"] == {
        "contract.hpp": ci_test_engine.sha256(tmp_path / "contract.hpp")
    }
