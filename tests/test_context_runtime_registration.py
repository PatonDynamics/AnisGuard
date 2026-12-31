import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from anisguard.platform import deployment_transaction as tx  # noqa: E402
from anisguard.platform import runtime_registration as registration  # noqa: E402
from scripts.qualify_context_runtime import REQUIRED_CHECKS  # noqa: E402


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _write(path, data, mode=0o640):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(mode)


def setup_case(tmp_path):
    root = tmp_path / "repo"
    home = tmp_path / "home"
    old = root / ".codex/recovery/runtime-v3"
    runtime = root / ".codex/recovery/runtime-v4"
    root.mkdir()
    home.mkdir()
    _write(old / "gem-core", b"old native", 0o755)
    _write(old / "context_controller_host.py", b"# old host\n")
    source_root = Path(__file__).resolve().parents[1]
    # File-transaction tests never execute the engine. Real stdio uses the
    # shared current-source native fixture in the qualification tests.
    payload = {
        "context_controller_host.py": b"# sealed transaction fixture\n",
        "gem-core": b"transaction fixture native\n",
    }
    for name, raw in payload.items():
        _write(runtime / name, raw, 0o755 if name == "gem-core" else 0o640)
    identity = {
        "schema": 1,
        "entries": ["context_controller_host.py"],
        "files": {
            name: {"bytes": len(raw), "sha256": _sha(raw)}
            for name, raw in payload.items()
        },
    }
    manifest = {
        **identity,
        "runtime_id": _sha(
            json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
        ),
    }
    _write(runtime / "CONTEXT_RUNTIME.json", json.dumps(manifest).encode(), 0o444)
    _write(
        root / ".codex/config.toml",
        (
            """[mcp_servers.anisguard-experimental-controller-host]
command = "python3"
"""
            + f'args = ["{old}/context_controller_host.py", "--repo", "{root}", '
            + f'"--native", "{old}/gem-core"] # note {old}/gem-core\n'
            + f'''extra = "keep me"
unknown_path = "{old}/gem-core"
'''
        ).encode(),
    )
    _write(
        home / ".codex/config.toml",
        (
            f'''unrelated = "preserve"
[mcp_servers.anisguard]
command = "{old}/gem-core"
args = ["mcp"]
cwd = "{root}"
'''
            + f'env = {{ "ANISGUARD_REPO_ROOT" = "{root}", '
            + f'"ANISGUARD_RUNTIME_ROOT" = "{old}", CUSTOM = "keep" }}\n'
        ).encode(),
        0o600,
    )
    vscode = {
        "other": {"keep": True},
        "servers": {
            "anisguard-memory": {
                "type": "stdio",
                "command": str(old / "gem-core"),
                "args": ["mcp"],
                "cwd": "${workspaceFolder}",
                "env": {
                    "ANISGUARD_REPO_ROOT": "${workspaceFolder}",
                    "ANISGUARD_RUNTIME_ROOT": str(old),
                    "CUSTOM": "keep",
                },
            }
        },
    }
    _write(root / ".vscode/mcp.json", (json.dumps(vscode, indent=2) + "\n").encode())
    evidence_dir = root / "qualification"
    evidence = b"qualification test evidence\n"
    _write(evidence_dir / "evidence/result.json", evidence)
    fixture = evidence_dir / "fixture/repo"
    fixture.mkdir(parents=True)
    receipt = {
        "schema_version": 1,
        "kind": "context_runtime_qualification",
        "success": True,
        "runtime_id": manifest["runtime_id"],
        "runtime_root": str(runtime),
        "manifest_sha256": _sha((runtime / "CONTEXT_RUNTIME.json").read_bytes()),
        "native_sha256": _sha((runtime / "gem-core").read_bytes()),
        "checks": {name: True for name in REQUIRED_CHECKS},
        "repo_scope": str(fixture),
        "caller_repo_scope": str(source_root.resolve()),
        "command": [
            str(Path(sys.executable).resolve()),
            str(runtime / "context_controller_host.py"),
            "--repo",
            str(fixture),
            "--native",
            str(runtime / "gem-core"),
        ],
        "evidence": [{"path": "evidence/result.json", "sha256": _sha(evidence)}],
    }
    _write(evidence_dir / "qualification.json", (json.dumps(receipt) + "\n").encode())
    result = registration.preview(
        root,
        runtime,
        evidence_dir / "qualification.json",
        home=home,
        caller_repo_scope=str(source_root.resolve()),
    )
    preview_path = Path(result["preview_file"])
    preview_hash = _sha(preview_path.read_bytes())
    return root, home, runtime, evidence_dir, result, preview_hash


def _config_bytes(root, home):
    return [
        (root / ".codex/config.toml").read_bytes(),
        (home / ".codex/config.toml").read_bytes(),
        (root / ".vscode/mcp.json").read_bytes(),
    ]


def test_workspace_controller_repair_preserves_independent_client_bindings(tmp_path):
    root, home, runtime, evidence, _, _ = setup_case(tmp_path)
    (home / ".codex/config.toml").write_text('unrelated = "independent user config"\n')
    os.link(home / ".codex/config.toml", home / "other-config.toml")
    (root / ".vscode/mcp.json").write_text('{"servers": {"other": {}}}\n')
    before = _config_bytes(root, home)
    preview = registration.preview(
        root,
        runtime,
        evidence / "qualification.json",
        home=home,
        caller_repo_scope=str(REPO),
        workspace_controller_only=True,
    )
    assert [target["target_id"] for target in preview["targets"]] == [
        "workspace_codex_config"
    ]
    preview_hash = _sha(Path(preview["preview_file"]).read_bytes())
    applied = registration.apply(root, preview["preview_id"], preview_hash, home=home)
    assert applied["state"] == "applied"
    after = _config_bytes(root, home)
    assert str(runtime / "context_controller_host.py").encode() in after[0]
    assert after[1:] == before[1:]
    assert registration.reverse(root, preview["preview_id"], home=home)["state"] == (
        "reversed"
    )
    assert _config_bytes(root, home) == before


def test_coordinated_rotation_after_workspace_only_repair(tmp_path):
    root, home, runtime, evidence, _, _ = setup_case(tmp_path)
    before = _config_bytes(root, home)
    options = {"home": home, "caller_repo_scope": str(REPO)}
    qualification = evidence / "qualification.json"
    repair = registration.preview(
        root, runtime, qualification, workspace_controller_only=True, **options
    )
    repair_hash = _sha(Path(repair["preview_file"]).read_bytes())
    registration.apply(root, repair["preview_id"], repair_hash, home=home)
    repaired = _config_bytes(root, home)
    assert repaired[0] != before[0] and repaired[1:] == before[1:]
    rotation = registration.preview(root, runtime, qualification, **options)
    rotation_hash = _sha(Path(rotation["preview_file"]).read_bytes())
    registration.apply(root, rotation["preview_id"], rotation_hash, home=home)
    assert all(
        str(runtime / "gem-core").encode() in raw for raw in (_config_bytes(root, home))
    )
    registration.reverse(root, rotation["preview_id"], home=home)
    assert _config_bytes(root, home) == repaired


def test_rotation_accepts_the_repository_native_vscode_binding(tmp_path):
    root, home, runtime, evidence, _, _ = setup_case(tmp_path)
    target = root / ".vscode/mcp.json"
    config = json.loads(target.read_bytes())
    route = config["servers"]["anisguard-memory"]
    route["command"] = "${workspaceFolder}/gem-core"
    route["env"].pop("ANISGUARD_RUNTIME_ROOT")
    target.write_text(json.dumps(config))
    before = target.read_bytes()
    options = {"home": home, "caller_repo_scope": str(REPO)}
    preview = registration.preview(
        root, runtime, evidence / "qualification.json", **options
    )
    digest = _sha(Path(preview["preview_file"]).read_bytes())
    registration.apply(root, preview["preview_id"], digest, home=home)
    updated = json.loads(target.read_bytes())["servers"]["anisguard-memory"]
    assert updated["command"] == str(runtime / "gem-core")
    assert updated["env"]["ANISGUARD_RUNTIME_ROOT"] == str(runtime)
    assert updated["env"]["ANISGUARD_REPO_ROOT"] == "${workspaceFolder}"
    registration.reverse(root, preview["preview_id"], home=home)
    assert target.read_bytes() == before

    route["env"]["ANISGUARD_RUNTIME_ROOT"] = "/foreign/runtime"
    target.write_text(json.dumps(config))
    with pytest.raises(ValueError, match="repository-native binding"):
        registration.preview(root, runtime, evidence / "qualification.json", **options)


def test_noop_candidate_preview_apply_and_terminal_retry_are_successful(tmp_path):
    root, home, runtime, evidence, first, first_hash = setup_case(tmp_path)
    registration.apply(root, first["preview_id"], first_hash, home=home)
    before = _config_bytes(root, home)
    second = registration.preview(
        root,
        runtime,
        evidence / "qualification.json",
        home=home,
        caller_repo_scope=str(Path(__file__).resolve().parents[1]),
    )
    assert second["preview_id"] != first["preview_id"]
    assert all(t["before"] == t["after"] for t in second["targets"])
    preview_hash = _sha(Path(second["preview_file"]).read_bytes())
    assert (
        registration.apply(root, second["preview_id"], preview_hash, home=home)["state"]
        == "applied"
    )
    assert (
        registration.apply(root, second["preview_id"], preview_hash, home=home)["state"]
        == "already_applied"
    )
    assert _config_bytes(root, home) == before


def test_candidate_loss_does_not_prevent_receipted_inspection_or_reverse(tmp_path):
    root, home, runtime, _, preview, preview_hash = setup_case(tmp_path)
    before = _config_bytes(root, home)
    registration.apply(root, preview["preview_id"], preview_hash, home=home)
    runtime.rename(runtime.with_name("preserved-unavailable-candidate"))
    assert (
        registration.inspect(root, preview["preview_id"], home=home)["status"]
        == "applied"
    )
    assert (
        registration.reverse(root, preview["preview_id"], home=home)["state"]
        == "reversed"
    )
    assert _config_bytes(root, home) == before


def test_preview_binds_candidate_qualification_unknown_content_and_modes(tmp_path):
    root, home, runtime, evidence, result, _ = setup_case(tmp_path)
    assert result["status"] == "preview_only"
    assert len(result["targets"]) == 3
    assert [entry["target_id"] for entry in result["targets"]] == list(
        registration.TARGET_IDS
    )
    plan = json.loads(Path(result["preview_file"]).read_text())
    assert all(
        "before_b64" in entry and "after_b64" in entry for entry in plan["targets"]
    )
    assert [entry["before"]["mode"] for entry in plan["targets"]] == [
        0o640,
        0o600,
        0o640,
    ]
    assert b'extra = "keep me"' in Path(plan["targets"][0]["path"]).read_bytes()
    assert (
        f'unknown_path = "{root}/.codex/recovery/runtime-v3/gem-core"'.encode()
        in Path(plan["targets"][0]["path"]).read_bytes()
    )
    proposed_workspace = __import__("base64").b64decode(plan["targets"][0]["after_b64"])
    assert (
        f"# note {root}/.codex/recovery/runtime-v3/gem-core".encode()
        in proposed_workspace
    )
    assert b'CUSTOM = "keep"' in Path(plan["targets"][1]["path"]).read_bytes()
    assert json.loads(Path(plan["targets"][2]["path"]).read_text())["other"] == {
        "keep": True
    }
    assert evidence.exists() and runtime.exists()


def test_apply_and_reverse_preserve_modes_and_are_idempotent(tmp_path):
    root, home, _, _, result, preview_hash = setup_case(tmp_path)
    applied = registration.apply(root, result["preview_id"], preview_hash, home=home)
    assert applied["state"] == "applied"
    assert [
        Path(item["path"]).stat().st_mode & 0o777 for item in result["targets"]
    ] == [0o640, 0o600, 0o640]
    assert (
        registration.apply(root, result["preview_id"], preview_hash, home=home)["state"]
        == "already_applied"
    )
    reversed_result = registration.reverse(root, result["preview_id"], home=home)
    assert reversed_result["state"] == "reversed"
    assert (
        registration.reverse(root, result["preview_id"], home=home)["state"]
        == "already_reversed"
    )
    assert [
        Path(item["path"]).stat().st_mode & 0o777 for item in result["targets"]
    ] == [0o640, 0o600, 0o640]


def test_apply_preflights_all_targets_and_refuses_drift(tmp_path):
    root, home, _, _, result, preview_hash = setup_case(tmp_path)
    before = _config_bytes(root, home)
    target = Path(result["targets"][1]["path"])
    target.write_bytes(target.read_bytes() + b"# user change\n")
    with pytest.raises(ValueError, match="drift"):
        registration.apply(root, result["preview_id"], preview_hash, home=home)
    current = _config_bytes(root, home)
    assert current[0] == before[0] and current[2] == before[2]


def test_partial_apply_has_durable_journal_and_can_resume(tmp_path, monkeypatch):
    root, home, _, _, result, preview_hash = setup_case(tmp_path)
    original_atomic = tx.atomic
    second = Path(result["targets"][1]["path"])
    failed = {"done": False}

    def fail_second(path, content, mode=0o600, *, pre_replace=None):
        if Path(path) == second and not failed["done"]:
            failed["done"] = True
            raise OSError("simulated interruption")
        return original_atomic(path, content, mode, pre_replace=pre_replace)

    monkeypatch.setattr(tx, "atomic", fail_second)
    with pytest.raises(ValueError, match="partially applied"):
        registration.apply(root, result["preview_id"], preview_hash, home=home)
    monkeypatch.setattr(tx, "atomic", original_atomic)
    assert (
        registration.inspect(root, result["preview_id"], home=home)["status"]
        == "partial"
    )
    assert (
        registration.apply(root, result["preview_id"], preview_hash, home=home)["state"]
        == "applied"
    )


def test_reverse_refuses_mixed_drift_before_restoring_any_file(tmp_path):
    root, home, _, _, result, preview_hash = setup_case(tmp_path)
    registration.apply(root, result["preview_id"], preview_hash, home=home)
    first, second = [Path(item["path"]) for item in result["targets"][:2]]
    before_first = first.read_bytes()
    second.write_bytes(second.read_bytes() + b"# drift\n")
    with pytest.raises(ValueError, match="drift"):
        registration.reverse(root, result["preview_id"], home=home)
    assert first.read_bytes() == before_first


def test_candidate_qualification_and_evidence_tampering_fail_closed(tmp_path):
    root, home, runtime, evidence, result, preview_hash = setup_case(tmp_path)
    evidence_file = evidence / "evidence/result.json"
    evidence_file.write_bytes(b"tampered\n")
    with pytest.raises(ValueError, match="evidence hash"):
        registration.apply(root, result["preview_id"], preview_hash, home=home)
    evidence_file.write_bytes(b"qualification test evidence\n")
    host = runtime / "context_controller_host.py"
    host.chmod(0o644)
    with host.open("ab") as handle:
        handle.write(b"tampered")
    with pytest.raises(ValueError, match="identity mismatch"):
        registration.apply(root, result["preview_id"], preview_hash, home=home)


def test_symlink_target_and_invalid_structured_config_are_refused(tmp_path):
    root, home, runtime, evidence, _, _ = setup_case(tmp_path)
    target = root / ".vscode/mcp.json"
    real = root / ".vscode/real.json"
    target.rename(real)
    target.symlink_to(real)
    with pytest.raises(ValueError, match="Linked path"):
        registration.preview(
            root,
            runtime,
            evidence / "qualification.json",
            home=home,
            caller_repo_scope=str(Path(__file__).resolve().parents[1]),
        )


def test_tampered_preview_payload_is_detected(tmp_path):
    root, home, _, _, result, _ = setup_case(tmp_path)
    preview_path = Path(result["preview_file"])
    data = json.loads(preview_path.read_text())
    data["targets"][0]["path"] = str(root / "important.txt")
    preview_path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="identity payload"):
        registration.inspect(root, result["preview_id"], home=home)


def test_cli_help_imports_from_an_unrelated_working_directory(tmp_path):
    script = (
        Path(__file__).resolve().parents[1] / "scripts/manage_context_registration.py"
    )
    proc = subprocess.run(
        [sys.executable, str(script), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert proc.returncode == 0
    assert "preview" in proc.stdout and "reverse" in proc.stdout


def test_wrong_home_is_rejected_before_any_target_read(tmp_path, monkeypatch):
    root, home, _, _, result, preview_hash = setup_case(tmp_path)
    wrong_home = tmp_path / "other-home"
    wrong_home.mkdir()
    _write(wrong_home / ".codex/config.toml", b"foreign = true\n")
    before = _config_bytes(root, home)

    def forbidden_read(_path):
        raise AssertionError("target read occurred before trusted home validation")

    monkeypatch.setattr(registration, "_target_state", forbidden_read)
    with pytest.raises(ValueError, match="different trusted home"):
        registration.apply(root, result["preview_id"], preview_hash, home=wrong_home)
    assert _config_bytes(root, home) == before
    with pytest.raises(ValueError, match="different trusted home"):
        registration.inspect(root, result["preview_id"], home=wrong_home)
    with pytest.raises(ValueError, match="different trusted home"):
        registration.reverse(root, result["preview_id"], home=wrong_home)
    assert not (wrong_home / ".codex/config.toml.lock").exists()


def test_empty_or_linked_pending_receipt_cannot_apply_any_target(tmp_path):
    root, home, _, _, result, preview_hash = setup_case(tmp_path)
    before = _config_bytes(root, home)
    receipt_path = Path(result["preview_file"]).parent / "receipt.json"
    receipt = {
        "schema_version": 1,
        "operation": "context_runtime_registration",
        "preview_id": result["preview_id"],
        "preview_sha256": preview_hash,
        "state": "pending",
        "targets": [],
    }
    tx.atomic(receipt_path, tx.encoded(receipt))
    with pytest.raises(ValueError, match="all expected targets"):
        registration.apply(root, result["preview_id"], preview_hash, home=home)
    assert _config_bytes(root, home) == before
    plan = json.loads(Path(result["preview_file"]).read_text())
    linked = registration._receipt_targets(plan)
    linked[1]["path"] = str(root / "foreign.toml")
    receipt["targets"] = linked
    tx.atomic(receipt_path, tx.encoded(receipt))
    with pytest.raises(ValueError, match="target binding mismatch"):
        registration.apply(root, result["preview_id"], preview_hash, home=home)
    assert _config_bytes(root, home) == before


def test_unexpected_or_non_boolean_qualification_checks_fail(tmp_path):
    root, home, runtime, evidence, _, _ = setup_case(tmp_path)
    receipt_path = evidence / "qualification.json"
    receipt = json.loads(receipt_path.read_text())
    receipt["checks"]["unexpected"] = True
    receipt_path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="exact passing check set"):
        registration.preview(
            root,
            runtime,
            receipt_path,
            home=home,
            caller_repo_scope=str(Path(__file__).resolve().parents[1]),
        )
    receipt["checks"].pop("unexpected")
    receipt["checks"][next(iter(REQUIRED_CHECKS))] = 1
    receipt_path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="exact passing check set"):
        registration.preview(
            root,
            runtime,
            receipt_path,
            home=home,
            caller_repo_scope=str(Path(__file__).resolve().parents[1]),
        )


def test_ambiguous_toml_and_json_configs_are_refused(tmp_path):
    root, home, runtime, evidence, _, _ = setup_case(tmp_path)
    workspace = root / ".codex/config.toml"
    workspace.write_text(workspace.read_text() + 'extra = "duplicate"\n')
    with pytest.raises(ValueError):
        registration.preview(
            root,
            runtime,
            evidence / "qualification.json",
            home=home,
            caller_repo_scope=str(Path(__file__).resolve().parents[1]),
        )

    json_root = tmp_path / "json-case"
    json_root.mkdir()
    root, home, runtime, evidence, _, _ = setup_case(json_root)
    vscode = root / ".vscode/mcp.json"
    vscode.write_text('{"servers": {}, "servers": {}}\n')
    with pytest.raises(ValueError, match="Ambiguous duplicate JSON key"):
        registration.preview(
            root,
            runtime,
            evidence / "qualification.json",
            home=home,
            caller_repo_scope=str(Path(__file__).resolve().parents[1]),
        )


def test_terminal_apply_and_reverse_refuse_new_drift(tmp_path):
    root, home, _, _, result, preview_hash = setup_case(tmp_path)
    registration.apply(root, result["preview_id"], preview_hash, home=home)
    target = Path(result["targets"][0]["path"])
    target.write_bytes(target.read_bytes() + b"# after terminal\n")
    with pytest.raises(ValueError, match="drift"):
        registration.apply(root, result["preview_id"], preview_hash, home=home)
    with pytest.raises(ValueError, match="drift"):
        registration.reverse(root, result["preview_id"], home=home)


def test_already_reversed_refuses_terminal_drift(tmp_path):
    root, home, _, _, result, preview_hash = setup_case(tmp_path)
    registration.apply(root, result["preview_id"], preview_hash, home=home)
    registration.reverse(root, result["preview_id"], home=home)
    target = Path(result["targets"][2]["path"])
    target.write_bytes(target.read_bytes() + b"# drift after reversal\n")
    with pytest.raises(ValueError, match="drift"):
        registration.reverse(root, result["preview_id"], home=home)


def test_pending_apply_receipt_can_be_reversed_after_one_unjournaled_write(tmp_path):
    root, home, _, _, result, preview_hash = setup_case(tmp_path)
    directory = Path(result["preview_file"]).parent
    plan = json.loads(Path(result["preview_file"]).read_text())
    receipt = {
        "schema_version": 1,
        "operation": "context_runtime_registration",
        "preview_id": result["preview_id"],
        "preview_sha256": preview_hash,
        "state": "pending",
        "targets": registration._receipt_targets(plan),
    }
    tx.atomic(directory / "receipt.json", tx.encoded(receipt))
    first = plan["targets"][0]
    Path(first["path"]).write_bytes(__import__("base64").b64decode(first["after_b64"]))
    Path(first["path"]).chmod(first["after"]["mode"])
    result = registration.reverse(root, result["preview_id"], home=home)
    assert result["state"] == "reversed"
    assert _config_bytes(root, home) == [
        __import__("base64").b64decode(e["before_b64"]) for e in plan["targets"]
    ]


def test_interrupted_reverse_can_resume_and_keeps_prior_displaced_bytes(
    tmp_path, monkeypatch
):
    root, home, _, _, result, preview_hash = setup_case(tmp_path)
    registration.apply(root, result["preview_id"], preview_hash, home=home)
    second = Path(result["targets"][1]["path"])
    original = registration._durable_atomic
    interrupted = {"done": False}

    def kill_reverse(path, content, mode=0o600, *, pre_replace=None):
        if Path(path) == second and not interrupted["done"]:
            interrupted["done"] = True
            raise SystemExit("simulated hard stop")
        return original(path, content, mode, pre_replace=pre_replace)

    monkeypatch.setattr(registration, "_durable_atomic", kill_reverse)
    with pytest.raises(SystemExit):
        registration.reverse(root, result["preview_id"], home=home)
    monkeypatch.setattr(registration, "_durable_atomic", original)
    directory = Path(result["preview_file"]).parent
    receipt = json.loads((directory / "receipt.json").read_text())
    assert receipt["state"] == "reversing"
    old_attempt = Path(receipt["reverse_attempts"][0]["directory"])
    saved = list(old_attempt.glob("*.current"))
    assert saved
    assert (
        registration.reverse(root, result["preview_id"], home=home)["state"]
        == "reversed"
    )
    assert all(path.exists() for path in saved)


def test_preview_after_reverse_gets_a_new_operation_id(tmp_path):
    root, home, runtime, evidence, result, preview_hash = setup_case(tmp_path)
    registration.apply(root, result["preview_id"], preview_hash, home=home)
    registration.reverse(root, result["preview_id"], home=home)
    next_preview = registration.preview(
        root,
        runtime,
        evidence / "qualification.json",
        home=home,
        caller_repo_scope=str(Path(__file__).resolve().parents[1]),
    )
    assert next_preview["preview_id"] != result["preview_id"]


def test_unified_registration_applies_and_reverses_antigravity_plugin(
    tmp_path,
):
    import hashlib

    import scripts.prepare_context_runtime as pcr

    root, home, runtime, evidence, _, _ = setup_case(tmp_path)
    hook_payload = {
        "scripts/ordinary_chat_context.py": b"# hook adapter fixture\n",
        "scripts/prepare_context_runtime.py": b"# hook verifier fixture\n",
    }
    manifest = json.loads((runtime / "CONTEXT_RUNTIME.json").read_text())
    manifest["entries"] = sorted(
        set(manifest.get("entries", [])) | {"scripts/ordinary_chat_context.py"}
    )
    for rel, body in hook_payload.items():
        _write(runtime / rel, body, 0o644)
        manifest["files"][rel] = {"bytes": len(body), "sha256": pcr.sha(body)}
    identity = {k: manifest[k] for k in ("schema", "entries", "files")}
    manifest["runtime_id"] = pcr.sha(pcr.encoded(identity))
    manifest_path = runtime / "CONTEXT_RUNTIME.json"
    manifest_path.chmod(0o644)
    manifest_bytes = pcr.encoded(manifest)
    manifest_path.write_bytes(manifest_bytes)
    manifest_path.chmod(0o444)
    qual_path = evidence / "qualification.json"
    qual = json.loads(qual_path.read_text())
    qual["runtime_id"] = manifest["runtime_id"]
    qual["manifest_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()
    qual_path.write_bytes((json.dumps(qual) + "\n").encode("utf-8"))
    old_root = str(root / ".codex/recovery/runtime-v3")
    global_mcp = home / ".gemini/config/mcp_config.json"
    other_repo_cmd = "/tmp/unrelated/gem-core"
    global_before = (
        json.dumps(
            {
                "isolation_policies": {
                    "blocked_directories": ["/home/developer/sibling-app"]
                },
                "mcpServers": {
                    "anisguard-memory": {
                        "command": f"{old_root}/gem-core",
                        "args": ["mcp"],
                        "env": {
                            "ANISGUARD_REPO_ROOT": str(root),
                            "ANISGUARD_RUNTIME_ROOT": old_root,
                        },
                    },
                    "other-repo": {
                        "command": other_repo_cmd,
                        "args": ["mcp"],
                        "env": {
                            "ANISGUARD_REPO_ROOT": "/tmp/unrelated-repo",
                            "ANISGUARD_RUNTIME_ROOT": "/tmp/unrelated",
                        },
                    },
                },
            },
            indent=2,
        )
        + "\n"
    ).encode("utf-8")
    _write(global_mcp, global_before, 0o600)

    ag_cmd = f"python3 {old_root}/ordinary_chat_context.py antigravity"
    ag_hooks = root / ".agents/hooks.json"
    ag_hooks_before = (
        json.dumps(
            {
                "anisguard-ordinary-chat-context-v1": {
                    "SessionStart": [{"command": ag_cmd}]
                }
            },
            indent=2,
        )
        + "\n"
    ).encode("utf-8")
    _write(ag_hooks, ag_hooks_before, 0o644)

    codex_cmd = f"python3 {old_root}/ordinary_chat_context.py codex"
    codex_hooks = root / ".codex/hooks.json"
    codex_hooks_before = (
        json.dumps(
            {
                "hooks": {
                    "UserPromptSubmit": [
                        {
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": codex_cmd,
                                }
                            ]
                        }
                    ]
                }
            },
            indent=2,
        )
        + "\n"
    ).encode("utf-8")
    _write(codex_hooks, codex_hooks_before, 0o644)

    plugin_manifest = root / ".agents/plugins/anisguard-workspace/plugin.json"
    plugin_mcp = root / ".agents/plugins/anisguard-workspace/mcp_config.json"
    assert not plugin_manifest.exists()
    assert not plugin_mcp.exists()

    result = registration.preview(
        root,
        runtime,
        evidence / "qualification.json",
        home=home,
        caller_repo_scope=str(Path(__file__).resolve().parents[1]),
        unified=True,
    )
    target_ids = [t["target_id"] for t in result["targets"]]
    assert "antigravity_global_mcp" in target_ids
    assert "antigravity_workspace_plugin_manifest" in target_ids
    assert "antigravity_workspace_plugin_mcp" in target_ids
    assert "workspace_antigravity_hooks" in target_ids
    assert "workspace_codex_hooks" in target_ids

    preview_hash = hashlib.sha256(Path(result["preview_file"]).read_bytes()).hexdigest()
    applied = registration.apply(root, result["preview_id"], preview_hash, home=home)
    assert applied["state"] == "applied"

    updated_global = json.loads(global_mcp.read_text(encoding="utf-8"))
    assert updated_global["isolation_policies"] == {
        "blocked_directories": ["/home/developer/sibling-app"]
    }
    assert updated_global["mcpServers"]["other-repo"]["command"] == other_repo_cmd
    assert updated_global["mcpServers"]["anisguard-memory"]["command"] == str(
        runtime / "gem-core"
    )
    assert updated_global["mcpServers"]["anisguard-memory"]["env"][
        "ANISGUARD_RUNTIME_ROOT"
    ] == str(runtime)

    assert plugin_manifest.is_file()
    assert plugin_mcp.is_file()
    plugin_servers = json.loads(plugin_mcp.read_text(encoding="utf-8"))["mcpServers"]
    assert set(plugin_servers) == {"memory", "controller"}
    ctrl_args = plugin_servers["controller"]["args"]
    assert ctrl_args[ctrl_args.index("--client-id") + 1] == f"antigravity:{root.name}"

    hooks_doc = json.loads(ag_hooks.read_text(encoding="utf-8"))[
        "anisguard-ordinary-chat-context-v1"
    ]
    assert str(runtime) in hooks_doc["SessionStart"][0]["command"]
    assert "--allow-pre-invocation" in hooks_doc["PreInvocation"][0]["command"]
    assert (
        str(runtime)
        in (
            json.loads(codex_hooks.read_text(encoding="utf-8"))["hooks"][
                "UserPromptSubmit"
            ][0]["hooks"][0]["command"]
        )
    )

    reversed_state = registration.reverse(root, result["preview_id"], home=home)
    assert reversed_state["state"] == "reversed"
    assert global_mcp.read_bytes() == global_before


@pytest.mark.parametrize("include_siblings", [True, False])
def test_unified_registration_standardizes_managed_sibling_repos_and_preserves_isolation(  # noqa: E501
    tmp_path,
    include_siblings,
):
    import hashlib

    import scripts.prepare_context_runtime as pcr

    root, home, runtime, evidence, _, _ = setup_case(tmp_path)
    hook_payload = {
        "scripts/ordinary_chat_context.py": b"# hook adapter fixture\n",
        "scripts/prepare_context_runtime.py": b"# hook verifier fixture\n",
    }
    manifest = json.loads((runtime / "CONTEXT_RUNTIME.json").read_text())
    manifest["entries"] = sorted(
        set(manifest.get("entries", [])) | {"scripts/ordinary_chat_context.py"}
    )
    for rel, body in hook_payload.items():
        _write(runtime / rel, body, 0o644)
        manifest["files"][rel] = {"bytes": len(body), "sha256": pcr.sha(body)}
    identity = {k: manifest[k] for k in ("schema", "entries", "files")}
    manifest["runtime_id"] = pcr.sha(pcr.encoded(identity))
    manifest_path = runtime / "CONTEXT_RUNTIME.json"
    manifest_path.chmod(0o644)
    manifest_bytes = pcr.encoded(manifest)
    manifest_path.write_bytes(manifest_bytes)
    manifest_path.chmod(0o444)
    qual_path = evidence / "qualification.json"
    qual = json.loads(qual_path.read_text())
    qual["runtime_id"] = manifest["runtime_id"]
    qual["manifest_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()
    qual_path.write_bytes((json.dumps(qual) + "\n").encode("utf-8"))

    old_root = str(root / ".codex/recovery/runtime-v4")
    split_cmd = str(
        root
        / ".codex/recovery/20261111T-hela-live-cutover"
        / "antigravity-writer-runtime/gem-core"
    )
    global_mcp = home / ".gemini/config/mcp_config.json"
    global_before = (
        json.dumps(
            {
                "mcpServers": {
                    "anisguard-memory": {
                        "command": f"{old_root}/gem-core",
                        "args": ["mcp", "--repo", str(root)],
                        "cwd": str(root),
                        "env": {
                            "ANISGUARD_REPO_ROOT": str(root),
                            "ANISGUARD_RUNTIME_ROOT": old_root,
                        },
                    },
                    "anisguard-creative-solutions": {
                        "command": split_cmd,
                        "args": ["mcp", "--repo", "/tmp/creative-solutions"],
                        "cwd": "/tmp/creative-solutions",
                        "env": {
                            "ANISGUARD_REPO_ROOT": "/tmp/creative-solutions",
                            "ANISGUARD_RUNTIME_ROOT": str(root),
                            "GEM_CORE_INDEX_PATH": "/tmp/creative-solutions/.index",
                        },
                    },
                    "anisguard-peerworkstation": {
                        "command": str(root / "gem-core"),
                        "args": ["mcp", "--repo", "/tmp/peerworkstation"],
                        "env": {
                            "ANISGUARD_REPO_ROOT": "/tmp/peerworkstation",
                            "ANISGUARD_RUNTIME_ROOT": str(root),
                        },
                    },
                    "proprietary-app": {
                        "command": "/tmp/proprietary/gem-core",
                        "args": ["mcp", "--repo", "/tmp/proprietary-repo"],
                        "cwd": "/tmp/proprietary-repo",
                        "env": {
                            "ANISGUARD_REPO_ROOT": "/tmp/proprietary-repo",
                            "ANISGUARD_RUNTIME_ROOT": "/tmp/proprietary",
                        },
                    },
                }
            },
            indent=2,
        )
        + "\n"
    ).encode("utf-8")
    _write(global_mcp, global_before, 0o600)

    ag_hooks = root / ".agents/hooks.json"
    _write(
        ag_hooks,
        json.dumps(
            {
                "anisguard-ordinary-chat-context-v1": {
                    "SessionStart": [
                        {
                            "command": (
                                f"python3 {old_root}/ordinary_chat_context.py"
                                " antigravity"
                            )
                        }
                    ]
                }
            },
            indent=2,
        ).encode("utf-8"),
        0o644,
    )
    codex_hooks = root / ".codex/hooks.json"
    _write(
        codex_hooks,
        json.dumps(
            {
                "hooks": {
                    "UserPromptSubmit": [
                        {
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": (
                                        f"python3 {old_root}/ordinary_chat_context.py"
                                        " codex"
                                    ),
                                }
                            ]
                        }
                    ]
                }
            },
            indent=2,
        ).encode("utf-8"),
        0o644,
    )

    result = registration.preview(
        root,
        runtime,
        evidence / "qualification.json",
        home=home,
        caller_repo_scope=str(Path(__file__).resolve().parents[1]),
        unified=True,
        include_siblings=include_siblings,
    )
    preview_hash = hashlib.sha256(Path(result["preview_file"]).read_bytes()).hexdigest()
    applied = registration.apply(root, result["preview_id"], preview_hash, home=home)
    assert applied["state"] == "applied"

    servers = json.loads(global_mcp.read_text(encoding="utf-8"))["mcpServers"]
    assert servers["anisguard-memory"]["command"] == str(runtime / "gem-core")
    assert servers["anisguard-memory"]["env"]["ANISGUARD_RUNTIME_ROOT"] == str(runtime)

    creative = servers["anisguard-creative-solutions"]
    assert creative["command"] == (
        str(runtime / "gem-core") if include_siblings else split_cmd
    )
    assert creative["env"]["ANISGUARD_RUNTIME_ROOT"] == str(
        runtime if include_siblings else root
    )
    assert creative["env"]["ANISGUARD_REPO_ROOT"] == "/tmp/creative-solutions"
    assert creative["env"]["GEM_CORE_INDEX_PATH"] == "/tmp/creative-solutions/.index"
    assert creative["cwd"] == "/tmp/creative-solutions"

    peerworkstation = servers["anisguard-peerworkstation"]
    sibling_runtime = runtime if include_siblings else root
    assert peerworkstation["command"] == str(sibling_runtime / "gem-core")
    assert peerworkstation["env"]["ANISGUARD_RUNTIME_ROOT"] == str(sibling_runtime)
    assert peerworkstation["env"]["ANISGUARD_REPO_ROOT"] == "/tmp/peerworkstation"
    assert peerworkstation.get("cwd") == (
        "/tmp/peerworkstation" if include_siblings else None
    )
    if not include_siblings:
        before_servers = json.loads(global_before)["mcpServers"]
        assert creative == before_servers["anisguard-creative-solutions"]
        assert peerworkstation == before_servers["anisguard-peerworkstation"]

    proprietary = servers["proprietary-app"]
    assert proprietary["command"] == "/tmp/proprietary/gem-core"
    assert proprietary["env"]["ANISGUARD_RUNTIME_ROOT"] == "/tmp/proprietary"
    assert proprietary["env"]["ANISGUARD_REPO_ROOT"] == "/tmp/proprietary-repo"
    assert proprietary["cwd"] == "/tmp/proprietary-repo"

    reversed_state = registration.reverse(root, result["preview_id"], home=home)
    assert reversed_state["state"] == "reversed"
    assert global_mcp.read_bytes() == global_before


@pytest.mark.parametrize("include_siblings", [True, False])
def test_unified_registration_standardizes_codex_global_sibling_bridges(
    tmp_path, include_siblings
):
    import hashlib

    import tomllib

    import scripts.prepare_context_runtime as pcr

    root, home, runtime, evidence, _, _ = setup_case(tmp_path)
    hook_payload = {
        "scripts/ordinary_chat_context.py": b"# hook adapter fixture\n",
        "scripts/prepare_context_runtime.py": b"# hook verifier fixture\n",
    }
    manifest = json.loads((runtime / "CONTEXT_RUNTIME.json").read_text())
    manifest["entries"] = sorted(
        set(manifest.get("entries", [])) | {"scripts/ordinary_chat_context.py"}
    )
    for rel, body in hook_payload.items():
        _write(runtime / rel, body, 0o644)
        manifest["files"][rel] = {"bytes": len(body), "sha256": pcr.sha(body)}
    identity = {k: manifest[k] for k in ("schema", "entries", "files")}
    manifest["runtime_id"] = pcr.sha(pcr.encoded(identity))
    manifest_path = runtime / "CONTEXT_RUNTIME.json"
    manifest_path.chmod(0o644)
    manifest_bytes = pcr.encoded(manifest)
    manifest_path.write_bytes(manifest_bytes)
    manifest_path.chmod(0o444)
    qual_path = evidence / "qualification.json"
    qual = json.loads(qual_path.read_text())
    qual["runtime_id"] = manifest["runtime_id"]
    qual["manifest_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()
    qual_path.write_bytes((json.dumps(qual) + "\n").encode("utf-8"))

    old_root = str(root / ".codex/recovery/runtime-v3")
    codex_cfg = home / ".codex/config.toml"
    codex_before = (
        codex_cfg.read_text(encoding="utf-8")
        + f"""
[mcp_servers.anisguard_sibling_recovery]
command = "{root / "gem-core"}"
args = ["mcp"]
cwd = "/tmp/sibling-repo"

[mcp_servers.anisguard_sibling_recovery.env]
ANISGUARD_REPO_ROOT = "/tmp/sibling-repo"
ANISGUARD_RUNTIME_ROOT = "{root}"
ANISGUARD_HELA_MODE = "read_only"

[mcp_servers.node_repl]
command = "/usr/bin/node_repl"
args = []
"""
    ).encode("utf-8")
    _write(codex_cfg, codex_before, 0o600)

    global_mcp = home / ".gemini/config/mcp_config.json"
    _write(
        global_mcp,
        (
            json.dumps(
                {
                    "mcpServers": {
                        "anisguard-memory": {
                            "command": f"{old_root}/gem-core",
                            "args": ["mcp", "--repo", str(root)],
                            "cwd": str(root),
                            "env": {
                                "ANISGUARD_REPO_ROOT": str(root),
                                "ANISGUARD_RUNTIME_ROOT": old_root,
                            },
                        }
                    }
                },
                indent=2,
            )
            + "\n"
        ).encode("utf-8"),
        0o600,
    )
    _write(
        root / ".agents/hooks.json",
        json.dumps(
            {
                "anisguard-ordinary-chat-context-v1": {
                    "SessionStart": [
                        {
                            "command": (
                                f"python3 {old_root}/ordinary_chat_context.py"
                                " antigravity"
                            )
                        }
                    ]
                }
            },
            indent=2,
        ).encode("utf-8"),
        0o644,
    )
    _write(
        root / ".codex/hooks.json",
        json.dumps(
            {
                "hooks": {
                    "UserPromptSubmit": [
                        {
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": (
                                        f"python3 {old_root}/ordinary_chat_context.py"
                                        " codex"
                                    ),
                                }
                            ]
                        }
                    ]
                }
            },
            indent=2,
        ).encode("utf-8"),
        0o644,
    )

    result = registration.preview(
        root,
        runtime,
        evidence / "qualification.json",
        home=home,
        caller_repo_scope=str(Path(__file__).resolve().parents[1]),
        unified=True,
        include_siblings=include_siblings,
    )
    preview_hash = hashlib.sha256(Path(result["preview_file"]).read_bytes()).hexdigest()
    applied = registration.apply(root, result["preview_id"], preview_hash, home=home)
    assert applied["state"] == "applied"

    parsed = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))["mcp_servers"]
    assert parsed["anisguard"]["command"] == str(runtime / "gem-core")
    assert parsed["anisguard"]["env"]["ANISGUARD_RUNTIME_ROOT"] == str(runtime)
    sibling_runtime = runtime if include_siblings else root
    recovery = parsed["anisguard_sibling_recovery"]
    assert recovery["command"] == str(sibling_runtime / "gem-core")
    recovery_env = recovery["env"]
    assert recovery_env["ANISGUARD_RUNTIME_ROOT"] == str(sibling_runtime)
    if not include_siblings:
        assert (
            recovery
            == tomllib.loads(codex_before.decode())["mcp_servers"][
                "anisguard_sibling_recovery"
            ]
        )
    assert recovery_env["ANISGUARD_REPO_ROOT"] == "/tmp/sibling-repo"
    assert recovery_env["ANISGUARD_HELA_MODE"] == "read_only"
    assert parsed["node_repl"]["command"] == "/usr/bin/node_repl"

    reversed_state = registration.reverse(root, result["preview_id"], home=home)
    assert reversed_state["state"] == "reversed"
    assert codex_cfg.read_bytes() == codex_before
