"""Actual deployer rendering with hash-bound project writes and restoration."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

import server
from anisguard.platform import deployment_transaction as transaction

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    root = tmp_path / "projects"
    root.mkdir()
    repo = root / "owner's project"
    (repo / ".git").mkdir(parents=True)
    (repo / ".agents").mkdir()
    (repo / "AGENTS.md").write_text("# Owner instructions\nPreserve these.\n")
    (repo / ".agents/mcp_config.json").write_text(
        json.dumps({"mcpServers": {"other": {"command": "owner"}}})
    )
    config = {"cb-rotate": False, "cb-globalmemory": False}

    def prepare():
        return transaction.prepare(
            root, [repo], config, "", True, ROOT, server._deployment_command
        )

    return root, repo, home, config, prepare


def files(root):
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and transaction.RECOVERY not in p.parts
    }


def test_preview_is_read_only_and_apply_matches_then_reverses(workspace):
    root, repo, home, _, prepare = workspace
    before = files(root)
    plan = prepare()
    preview = transaction.public_preview(plan)
    assert files(root) == before
    assert files(home) == {}
    assert preview["changes"]
    assert prepare()["preview_id"] == plan["preview_id"]
    receipt = transaction.apply(plan, preview["preview_id"])
    for entry in plan["files"]:
        assert transaction.snapshot(entry["path"])[0] == entry["after"]
    mcp = json.loads((repo / ".agents/mcp_config.json").read_text())
    assert mcp["mcpServers"]["other"]["command"] == "owner"
    managed = mcp["mcpServers"]["anisguard-memory"]
    assert managed["cwd"] == str(repo)
    assert managed["env"]["ANISGUARD_REPO_ROOT"] == str(repo)
    assert managed["env"]["ANISGUARD_HELA_STATE_PATH"].startswith(str(repo))
    reverse = transaction.reverse(root, receipt)
    assert reverse["reversed"] is False
    transaction.reverse(root, receipt, reverse["preview_id"])
    assert files(root) == before
    with pytest.raises(ValueError, match="eligible"):
        transaction.reverse(root, receipt)


@pytest.mark.parametrize("drift", ("file", "config", "selection"))
def test_apply_refuses_stale_preview(workspace, drift):
    root, repo, _, config, prepare = workspace
    old = prepare()
    if drift == "file":
        (repo / "AGENTS.md").write_text("New owner content\n")
    elif drift == "config":
        config["slider-context"] = 35
    else:
        (repo / ".agents/shield_config.json").write_text('{"new":true}')
    before = files(root)
    with pytest.raises(ValueError, match="Preview no longer"):
        transaction.apply(prepare(), old["preview_id"])
    assert files(root) == before


def test_reverse_refuses_owner_edit_without_partial_restore(workspace):
    root, repo, _, _, prepare = workspace
    plan = prepare()
    receipt = transaction.apply(plan, plan["preview_id"])
    (repo / ".agents/shield_config.json").write_text('{"owner":"edited"}')
    before = files(root)
    with pytest.raises(ValueError, match="Changed after apply"):
        transaction.reverse(root, receipt)
    assert files(root) == before


def test_manual_exclusions_preview_apply_and_reverse_are_one_receipt(workspace):
    _, repo, _, _, _ = workspace
    copilot = repo / ".copilotignore"
    aiexclude = repo / ".aiexclude"
    copilot.write_bytes(b"owner/copilot-rule/\n")
    aiexclude.write_bytes(b"owner/ai-rule/\n")
    before = {copilot: copilot.read_bytes(), aiexclude: aiexclude.read_bytes()}

    plan = transaction.prepare_manual_exclusions(repo, runtime=ROOT)
    preview = transaction.public_manual_exclusions_preview(plan)

    assert len(preview["changes"]) == 2
    assert all(Path(change["path"]).is_file() for change in preview["changes"])
    assert {copilot: copilot.read_bytes(), aiexclude: aiexclude.read_bytes()} == before
    assert (
        transaction.prepare_manual_exclusions(repo, runtime=ROOT)["preview_id"]
        == plan["preview_id"]
    )

    applied = transaction.apply_manual_exclusions(
        repo, preview["preview_id"], runtime=ROOT
    )
    assert applied["success"] and applied["files_applied"]
    assert "owner/copilot-rule/" in copilot.read_text()
    assert "owner/ai-rule/" in aiexclude.read_text()
    receipt = json.loads((Path(applied["receipt_dir"]) / "receipt.json").read_text())
    assert receipt["operation"] == "manual_exclusions"
    assert len(receipt["files"]) == 2

    reverse = transaction.preview_manual_exclusions_reverse(
        repo, applied["receipt_dir"]
    )
    assert len(reverse["paths"]) == 2
    transaction.reverse_manual_exclusions(
        repo, applied["receipt_dir"], reverse["preview_id"]
    )
    assert {copilot: copilot.read_bytes(), aiexclude: aiexclude.read_bytes()} == before


def test_manual_exclusions_refuse_changed_preimage(workspace):
    _, repo, _, _, _ = workspace
    plan = transaction.prepare_manual_exclusions(repo, runtime=ROOT)
    changed = repo / ".aiexclude"
    changed.write_text("owner edit after preview\n")
    before = changed.read_bytes()
    with pytest.raises(ValueError, match="changed since preview"):
        transaction.apply_manual_exclusions(repo, plan["preview_id"], runtime=ROOT)
    assert changed.read_bytes() == before
    assert not (repo / ".copilotignore").exists()


def test_manual_exclusions_recover_first_file_when_second_write_fails(
    workspace, monkeypatch
):
    _, repo, _, _, _ = workspace
    copilot = repo / ".copilotignore"
    aiexclude = repo / ".aiexclude"
    copilot.write_text("owner/copilot\n")
    aiexclude.write_text("owner/aiexclude\n")
    before = {copilot: copilot.read_bytes(), aiexclude: aiexclude.read_bytes()}
    plan = transaction.prepare_manual_exclusions(repo, runtime=ROOT)
    original_atomic = transaction.atomic

    def fail_second(path, content, mode=0o600, *, pre_replace=None):
        if Path(path).name == ".aiexclude":
            raise OSError("injected second-file failure")
        return original_atomic(path, content, mode, pre_replace=pre_replace)

    monkeypatch.setattr(transaction, "atomic", fail_second)
    with pytest.raises(
        ValueError, match="Apply incomplete; recovery receipt:"
    ) as error:
        transaction.apply_manual_exclusions(repo, plan["preview_id"], runtime=ROOT)
    receipt_dir = Path(
        str(error.value).split("recovery receipt: ", 1)[1].split(":", 1)[0]
    )
    receipt = json.loads((receipt_dir / "receipt.json").read_text())
    assert receipt["state"] == "failed"
    assert receipt["files"][0]["path"] == str(copilot)
    assert copilot.read_bytes() != before[copilot]
    monkeypatch.setattr(transaction, "atomic", original_atomic)
    reverse = transaction.preview_manual_exclusions_reverse(repo, receipt_dir)
    transaction.reverse_manual_exclusions(repo, receipt_dir, reverse["preview_id"])
    assert {copilot: copilot.read_bytes(), aiexclude: aiexclude.read_bytes()} == before


def test_shared_memory_has_separate_scope_and_private_files(workspace):
    root, repo, home, config, prepare = workspace
    config["cb-globalmemory"] = True
    plan = prepare()
    preview = transaction.public_preview(plan)
    assert (
        len(
            [x for x in preview["changes"] if x["scope"] == "shared_workstation_memory"]
        )
        == 3
    )
    assert files(home) == {}
    receipt = transaction.apply(plan, plan["preview_id"])
    assert (
        home / ".anisguard/memory/global/global_core.md"
    ).stat().st_mode & 0o777 == 0o600
    managed = json.loads((repo / ".agents/mcp_config.json").read_text())["mcpServers"][
        "anisguard-memory"
    ]
    assert managed["env"]["ANISGUARD_GLOBAL_MEMORY_ROOT"] == str(
        home / ".anisguard/memory/global"
    )
    transaction.reverse(root, receipt, transaction.reverse(root, receipt)["preview_id"])
    assert files(home) == {}


def test_symlink_refused_before_render(workspace, tmp_path):
    root, repo, _, _, prepare = workspace
    other = tmp_path / "owner.txt"
    other.write_text("Owner content")
    (repo / "CLAUDE.md").symlink_to(other)
    before = files(root)
    with pytest.raises(ValueError, match="Linked"):
        prepare()
    assert files(root) == before


@pytest.mark.parametrize("invalid", ("markers", "duplicate_json"))
def test_ambiguous_owner_input_is_preserved(workspace, invalid):
    root, repo, _, _, prepare = workspace
    if invalid == "markers":
        (repo / "AGENTS.md").write_text(
            "Owner text\n<!-- ANISGUARD:BEGIN -->\nUnclosed block\n"
        )
    else:
        (repo / ".agents/mcp_config.json").write_text(
            '{"mcpServers":{},"mcpServers":{"owner":{}}}'
        )
    before = files(root)
    with pytest.raises(ValueError, match="Ambiguous"):
        prepare()
    assert files(root) == before


def test_read_only_target_is_preserved(workspace):
    root, repo, _, _, prepare = workspace
    (repo / "AGENTS.md").chmod(0o444)
    before = files(root)
    plan = prepare()
    with pytest.raises(ValueError, match="Read-only"):
        transaction.apply(plan, plan["preview_id"])
    assert files(root) == before


@pytest.mark.parametrize("damage", ("payload", "receipt_symlink", "permissions"))
def test_damaged_receipt_cannot_restore_files(workspace, damage):
    root, _, _, _, prepare = workspace
    plan = prepare()
    directory = Path(transaction.apply(plan, plan["preview_id"]))
    before = files(root)
    receipt = directory / "receipt.json"
    value = json.loads(receipt.read_bytes())
    if damage == "payload":
        next(directory.glob("*.after")).write_text("Damaged payload")
    elif damage == "receipt_symlink":
        receipt.rename(directory / "original.json")
        receipt.symlink_to(directory / "original.json")
    else:
        value["files"][0]["before"]["mode"] = "invalid mode"
        receipt.write_text(json.dumps(value))
    with pytest.raises(ValueError):
        transaction.reverse(root, directory)
    assert files(root) == before


def test_interrupted_reverse_can_be_reviewed_and_resumed(workspace, monkeypatch):
    root, repo, _, _, prepare = workspace
    before = files(root)
    plan = prepare()
    directory = Path(transaction.apply(plan, plan["preview_id"]))
    preview = transaction.reverse(root, directory)
    original = transaction.atomic

    def interrupted(path, content, mode=0o600):
        if path == repo / ".agents/mcp_config.json":
            raise OSError("injected restoration failure")
        return original(path, content, mode)

    monkeypatch.setattr(transaction, "atomic", interrupted)
    with pytest.raises(OSError, match="restoration failure"):
        transaction.reverse(root, directory, preview["preview_id"])
    monkeypatch.setattr(transaction, "atomic", original)
    assert (
        json.loads((directory / "receipt.json").read_text())["state"]
        == "reverse_failed"
    )
    transaction.reverse(
        root, directory, transaction.reverse(root, directory)["preview_id"]
    )
    assert files(root) == before


def test_pending_receipt_can_recover_interrupted_apply(workspace, monkeypatch):
    root, repo, _, _, prepare = workspace
    before = files(root)
    plan = prepare()
    original = transaction.atomic
    count = 0

    def fail_second(path, content, mode=0o600):
        nonlocal count
        if transaction.RECOVERY not in path.parts and repo in path.parents:
            count += 1
            if count == 2:
                raise OSError("injected write failure")
        return original(path, content, mode)

    monkeypatch.setattr(transaction, "atomic", fail_second)
    with pytest.raises(ValueError, match="recovery receipt"):
        transaction.apply(plan, plan["preview_id"])
    monkeypatch.setattr(transaction, "atomic", original)
    receipt = next((root / transaction.RECOVERY).iterdir())
    assert json.loads((receipt / "receipt.json").read_text())["state"] == "failed"
    transaction.reverse(root, receipt, transaction.reverse(root, receipt)["preview_id"])
    assert files(root) == before


@pytest.mark.skipif(not shutil.which("pwsh"), reason="PowerShell unavailable")
def test_powershell_renderer_uses_actual_logical_paths(workspace):
    root, repo, _, config, _ = workspace

    def command(target, keywords, selected, saved, config, firewall):
        return [
            "pwsh",
            "-NoProfile",
            "-File",
            str(ROOT / "scripts" / "windows" / "Deploy-Shield.ps1"),
            "-TargetDirectory",
            target,
            "-NonInteractive",
            "-RepoListFile",
            selected,
            "-WorkflowConfigFile",
            saved,
            "-ApplyIdentityFirewall",
            "-DeployCognitiveMemory",
        ]

    plan = transaction.prepare(root, [repo], config, "", True, ROOT, command)
    receipt = transaction.apply(plan, plan["preview_id"])
    mcp = json.loads((repo / ".agents/mcp_config.json").read_text())
    entry = mcp["mcpServers"]["anisguard-memory"]
    assert entry["cwd"] == str(repo)
    assert entry["env"]["ANISGUARD_HELA_STATE_PATH"] == str(
        repo / ".agents/anisguard-hela-state-v2.txt"
    )
    transaction.reverse(root, receipt, transaction.reverse(root, receipt)["preview_id"])


@pytest.mark.skipif(not shutil.which("pwsh"), reason="PowerShell unavailable")
def test_native_powershell_transaction_preview_apply_reverse(workspace, tmp_path):
    root, repo, home, config, _ = workspace
    owner_metadata = {"owner": "Preserve nested settings"}
    for _ in range(25):
        owner_metadata = {"nested": owner_metadata}
    for name in ("mcp_config.json", "shield_config.json"):
        path = repo / ".agents" / name
        existing = json.loads(path.read_text()) if path.exists() else {}
        existing["owner_metadata"] = owner_metadata
        path.write_text(json.dumps(existing))
    request = {
        "root": str(root),
        "repos": [str(repo)],
        "home": str(home),
        "config": config,
        "identity_firewall": True,
    }

    def invoke(action, **extra):
        path = tmp_path / "request.json"
        path.write_text(json.dumps({**request, "action": action, **extra}))
        result = subprocess.run(
            [
                "pwsh",
                "-NoProfile",
                "-File",
                str(ROOT / "scripts/deployment_transaction.ps1"),
                "-RequestFile",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=120,
            env=dict(os.environ, XDG_CACHE_HOME=str(tmp_path / "host-cache")),
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads(result.stdout)

    before = files(root)
    preview = invoke("preview")
    assert preview["success"], preview
    assert files(root) == before
    assert files(home) == {}
    assert invoke("preview")["preview_id"] == preview["preview_id"]
    applied = invoke("apply", preview_id=preview["preview_id"])
    assert applied["success"], applied
    for name in ("mcp_config.json", "shield_config.json"):
        assert (
            json.loads((repo / ".agents" / name).read_text())["owner_metadata"]
            == owner_metadata
        )
    assert "Owner instructions" in (repo / "AGENTS.md").read_text()
    undo = invoke("reverse-preview", receipt_dir=applied["receipt_dir"])
    invoke("reverse", receipt_dir=applied["receipt_dir"], preview_id=undo["preview_id"])
    assert files(root) == before
