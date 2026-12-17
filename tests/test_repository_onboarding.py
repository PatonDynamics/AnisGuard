"""Unit tests for repository_onboarding module."""

import hashlib
import json
from pathlib import Path

import pytest

from anisguard.platform import repository_onboarding as ro


def test_inspect_repository_basic(tmp_path: Path):
    # Setup a sample repository with README.md, package.json, and .env.example
    readme = tmp_path / "README.md"
    readme.write_text(
        "# Game Engine Pro\n\nA modern 2D/3D physics-based game engine in C++ and Python.\n"
    )

    pkg = tmp_path / "package.json"
    pkg.write_text(
        json.dumps(
            {
                "name": "game-engine-ui",
                "description": "Frontend UI for Game Engine Pro",
                "main": "ui/main.js",
                "scripts": {"test": "npm test -- --coverage", "build": "vite build"},
            }
        )
    )
    (tmp_path / "ui").mkdir()
    (tmp_path / "ui" / "main.js").touch()

    env_ex = tmp_path / ".env.example"
    env_ex.write_text(
        "API_SECRET_KEY=placeholder\nDATABASE_URL=sqlite:///game.db\n# comment\nINVALID LINE\n"
    )

    result = ro.inspect_repository(tmp_path)
    assert result["success"] is True
    assert result["repo_scope"] == str(tmp_path)
    assert result["is_new_setup"] is True

    cards = result["cards"]
    assert cards["identity"]["name"] == "Game Engine Pro"
    assert "physics-based game engine" in cards["identity"]["purpose"]
    assert "ui/main.js" in cards["identity"]["entrypoints"]
    assert "API_SECRET_KEY" in cards["connections"]["sensitive_env_keys"]
    assert "DATABASE_URL" in cards["connections"]["sensitive_env_keys"]
    assert cards["invariants"]["test_command"] == "npm test"
    assert cards["invariants"]["build_command"] == "npm run build"


def test_inspect_repository_symlink_rejection(tmp_path: Path):
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    link_dir = tmp_path / "symlink"
    link_dir.symlink_to(real_dir)

    with pytest.raises(ValueError, match="Repository path must not contain symlinks"):
        ro.inspect_repository(link_dir)


def test_preview_and_apply_flow(tmp_path: Path):
    readme = tmp_path / "README.md"
    readme.write_text("# My Mini App\n\nA small microservice.\n")

    inspection = ro.inspect_repository(tmp_path)
    cards = inspection["cards"]

    preview = ro.preview_onboarding(tmp_path, cards)
    assert preview["success"] is True
    assert preview["preview_id"].startswith("prev-onb-")
    assert preview["total_targets"] == 2

    core_target = next(
        t
        for t in preview["targets"]
        if t["relative_path"] == ".agents/memory/core_memory.md"
    )
    assert core_target["exists"] is False
    assert core_target["pre_hash"] is None
    assert core_target["post_hash"] is not None
    assert "R1 — My Mini App Core Memory" in core_target["content"]

    # Apply requires matching preview_ack
    with pytest.raises(ValueError, match="Explicit confirmation required"):
        ro.apply_onboarding(tmp_path, preview, preview_ack="wrong-id")

    # Valid apply
    apply_result = ro.apply_onboarding(
        tmp_path, preview, preview_ack=preview["preview_id"]
    )
    assert apply_result["success"] is True
    assert apply_result["status"] == "applied"
    receipt_id = apply_result["receipt_id"]

    # Verify files created on disk
    core_file = tmp_path / ".agents" / "memory" / "core_memory.md"
    patterns_file = tmp_path / ".agents" / "memory" / "project_patterns.md"
    assert core_file.is_file()
    assert patterns_file.is_file()
    assert "R1 — My Mini App Core Memory" in core_file.read_text(encoding="utf-8")

    # Verify recovery receipt on disk
    receipt_file = (
        tmp_path / ".codex" / "recovery" / f"onboarding-{receipt_id}" / "RECEIPT.json"
    )
    assert receipt_file.is_file()
    receipt_data = json.loads(receipt_file.read_text(encoding="utf-8"))
    assert receipt_data["status"] == "applied"
    assert len(receipt_data["targets"]) == 2

    # Test reverse
    rev_result = ro.reverse_onboarding(tmp_path, receipt_id)
    assert rev_result["success"] is True
    assert rev_result["reversed"] is True

    # Files should be deleted since they didn't exist before onboarding
    assert not core_file.exists()
    assert not patterns_file.exists()


def test_apply_drift_refusal(tmp_path: Path):
    # Setup existing core_memory.md
    core_dir = tmp_path / ".agents" / "memory"
    core_dir.mkdir(parents=True)
    core_file = core_dir / "core_memory.md"
    core_file.write_text("# Initial Core\n")

    inspection = ro.inspect_repository(tmp_path)
    preview = ro.preview_onboarding(tmp_path, inspection["cards"])

    # Simulate drift before apply
    core_file.write_text("# Externally modified Core\n")

    with pytest.raises(ValueError, match="Target drifted"):
        ro.apply_onboarding(tmp_path, preview, preview_ack=preview["preview_id"])


def test_reverse_drift_refusal(tmp_path: Path):
    inspection = ro.inspect_repository(tmp_path)
    preview = ro.preview_onboarding(tmp_path, inspection["cards"])
    apply_result = ro.apply_onboarding(
        tmp_path, preview, preview_ack=preview["preview_id"]
    )
    receipt_id = apply_result["receipt_id"]

    # Modify the created file externally
    core_file = tmp_path / ".agents" / "memory" / "core_memory.md"
    core_file.write_text("# Drifted after apply\n")

    with pytest.raises(ValueError, match="has drifted since onboarding apply"):
        ro.reverse_onboarding(tmp_path, receipt_id)


def test_discovery_lists_real_files_and_selected_markdown_is_hash_bound(tmp_path: Path):
    repo = tmp_path / "project"
    repo.mkdir()
    docs = repo / "docs" / "setup"
    docs.mkdir(parents=True)
    guide = docs / "Install.md"
    guide.write_bytes(b"# Install\n\nProject setup instructions.\n")
    readme = repo / "README.md"
    readme.write_bytes(b"# Project\n\nA local application.\n")
    outside = tmp_path / "outside.md"
    outside.write_bytes(b"# Outside\n")
    (repo / "Linked.md").symlink_to(outside)
    (repo / "server.py").symlink_to(outside)
    (repo / "package.json").write_text(json.dumps({"main": "missing.js"}))
    (repo / "main.py").touch()

    inspection = ro.inspect_repository(repo)
    cards = inspection["cards"]
    assert inspection["markdown_files"] == ["README.md", "docs/setup/Install.md"]
    assert cards["identity"]["entrypoints"] == ["main.py"]
    assert cards["invariants"]["test_command"] == ""
    cards["identity"]["markdown_files"] = ["docs/setup/Install.md"]
    preview = ro.preview_onboarding(repo, cards)
    assert (
        hashlib.sha256(guide.read_bytes()).hexdigest() in preview["targets"][0]["diff"]
    )
    guide.write_bytes(b"# Updated\n")
    with pytest.raises(ValueError, match="Target drifted or the setup changed"):
        ro.apply_onboarding(repo, preview, preview["preview_id"])
    assert not (repo / ".agents").exists()


def test_apply_keeps_existing_memory_and_reversal_restores_exact_bytes(tmp_path: Path):
    memory = tmp_path / ".agents" / "memory"
    memory.mkdir(parents=True)
    core = memory / "core_memory.md"
    original = b"# Core\r\n\r\n## Existing owner notes\r\n\r\nKeep these bytes.\r\n"
    core.write_bytes(original)
    core.chmod(0o640)
    cards = ro.inspect_repository(tmp_path)["cards"]
    preview = ro.preview_onboarding(tmp_path, cards)
    result = ro.apply_onboarding(tmp_path, preview, preview["preview_id"])
    assert core.read_bytes().startswith(original)
    assert core.stat().st_mode & 0o777 == 0o640
    unchanged = ro.preview_onboarding(tmp_path, cards)
    assert all(target["unchanged"] for target in unchanged["targets"])

    ro.reverse_onboarding(tmp_path, result["receipt_id"])
    assert core.read_bytes() == original
    assert core.stat().st_mode & 0o777 == 0o640


def test_rejects_modified_preview_scope_and_reserved_markers(tmp_path: Path):
    cards = ro.inspect_repository(tmp_path)["cards"]
    preview = ro.preview_onboarding(tmp_path, cards)
    preview["targets"][0]["path"] = str(tmp_path / "other.md")
    with pytest.raises(ValueError, match="Preview file details changed"):
        ro.apply_onboarding(tmp_path, preview, preview["preview_id"])
    assert not (tmp_path / ".agents").exists()
    cards["identity"]["purpose"] = "\n<!-- ANISGUARD:REPOSITORY-ONBOARDING:END -->"
    with pytest.raises(ValueError, match="reserved onboarding markers"):
        ro.preview_onboarding(tmp_path, cards)
    cards["identity"]["purpose"] = ["wrong field shape"]
    with pytest.raises(ValueError, match="Invalid setup field"):
        ro.preview_onboarding(tmp_path, cards)


def test_manual_markdown_reference_and_plain_fields(tmp_path: Path):
    guide_dir = tmp_path / "packages" / "cli"
    guide_dir.mkdir(parents=True)
    guide = guide_dir / "Usage.md"
    guide.write_text("# Usage\n")
    cards = ro.inspect_repository(tmp_path)["cards"]
    cards["identity"].update(
        markdown_files=["packages/cli/Usage.md"],
        purpose="First line\n## This stays in the description",
    )
    preview = ro.preview_onboarding(tmp_path, cards)
    assert "packages/cli/Usage.md" in preview["markdown_references"]
    content = preview["targets"][0]["content"]
    assert "First line ## This stays in the description" in content
    assert "\n## This stays in the description" not in content


def test_refuses_unrecoverable_output_and_receipt_before_write(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setattr(ro.transaction, "MAX_FILE_BYTES", 96 * 1024)
    cards = ro.inspect_repository(tmp_path)["cards"]
    cards["identity"]["purpose"] = "x" * ro.transaction.MAX_FILE_BYTES
    with pytest.raises(ValueError, match="exceeds the file size limit"):
        ro.preview_onboarding(tmp_path, cards)

    cards["identity"]["purpose"] = ""
    memory = tmp_path / ".agents" / "memory"
    memory.mkdir(parents=True)
    core = memory / "core_memory.md"
    original = b"x" * (40 * 1024)
    core.write_bytes(original)
    preview = ro.preview_onboarding(tmp_path, cards)
    with pytest.raises(ValueError, match="too large for a recoverable setup receipt"):
        ro.apply_onboarding(tmp_path, preview, preview["preview_id"])
    assert core.read_bytes() == original
    assert not (memory / "project_patterns.md").exists()
    assert not (tmp_path / ".codex").exists()


def test_partial_apply_returns_receipt_and_can_undo_through_server(
    tmp_path: Path, monkeypatch
):
    from server import ShieldProHandler

    class Handler:
        def send_json(self, data, status=200):
            self.data = data
            self.status = status

    handler = Handler()
    cards = ro.inspect_repository(tmp_path)["cards"]
    preview = ro.preview_onboarding(tmp_path, cards)
    atomic = ro.transaction.atomic

    def stop_after_core(path, *args, **kwargs):
        if path.name == "project_patterns.md":
            raise OSError("Simulated write failure")
        return atomic(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(ro.transaction, "atomic", stop_after_core)
        ShieldProHandler.handle_api_repository_onboarding(
            handler,
            {
                "repo_scope": str(tmp_path),
                "preview": preview,
                "preview_ack": preview["preview_id"],
            },
            "apply",
        )

    assert handler.status == 500
    assert handler.data["success"] is False
    assert handler.data["status"] == "apply_incomplete"
    receipt_id = handler.data["receipt_id"]
    core = tmp_path / ".agents" / "memory" / "core_memory.md"
    assert core.is_file()
    ShieldProHandler.handle_api_repository_onboarding(
        handler,
        {"repo_scope": str(tmp_path), "receipt_id": receipt_id},
        "reverse",
    )
    assert handler.status == 200
    assert handler.data["reversed"] is True
    assert not core.exists()
