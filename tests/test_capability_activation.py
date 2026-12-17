import json
from pathlib import Path

import pytest

from anisguard.platform import plugin_context
from anisguard.platform.capability_activation import (
    ActivationError,
    CollisionError,
    DriftError,
    activate_automatic,
    apply_activation,
    hash_path_tree,
    preview_activation,
    reverse_activation,
)


@pytest.fixture
def test_env(tmp_path):
    fake_home = tmp_path / "user_home"
    fake_repo = tmp_path / "repo"
    fake_home.mkdir(parents=True)
    fake_repo.mkdir(parents=True)

    # Setup a sample skill in repo
    skill_dir = fake_repo / ".agents" / "skills" / "demo-skill"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: demo-skill\ndescription: Demo skill for activation tests.\n---\n# Demo Skill\n",
        encoding="utf-8",
    )
    (skill_dir / "helper.py").write_text("def run(): return 42\n", encoding="utf-8")

    return fake_home, fake_repo, skill_dir


def test_preview_generates_exact_pre_hash_and_preview_id(test_env):
    home, repo, skill_dir = test_env
    preview = preview_activation(
        skill_dir, "codex", "user", home=home, repo_root=repo, mode="manual"
    )

    assert preview["schema_version"] == 1
    assert preview["preview_id"].startswith("prev-")
    assert preview["mode"] == "manual"
    assert preview["item"]["name"] == "demo-skill"
    assert preview["item"]["item_type"] == "skill"
    assert preview["pre_hash"] is None
    assert preview["collision_plan"]["collision_detected"] is False
    assert preview["side_effects"] == "none_preview_only"

    target_path = Path(preview["target"]["target_path"])
    assert not target_path.exists()

    artifact = Path(preview["preview_artifact_path"])
    assert artifact.is_file()
    saved = json.loads(artifact.read_text(encoding="utf-8"))
    assert saved["preview_id"] == preview["preview_id"]


def test_manual_apply_refuses_without_ack(test_env):
    home, repo, skill_dir = test_env
    preview = preview_activation(
        skill_dir, "codex", "user", home=home, repo_root=repo, mode="manual"
    )

    with pytest.raises(ActivationError, match="requires explicit acknowledgement"):
        apply_activation(preview, ack="wrong-ack", home=home, repo_root=repo)


def test_apply_performs_atomic_install_structural_verification_and_discovery(test_env):
    home, repo, skill_dir = test_env
    preview = preview_activation(
        skill_dir, "codex", "user", home=home, repo_root=repo, mode="manual"
    )
    result = apply_activation(
        preview, ack=preview["preview_id"], home=home, repo_root=repo
    )

    assert result["success"] is True
    assert result["status"] == "applied"
    target_path = Path(result["target_path"])
    assert target_path.is_dir()
    assert (target_path / "SKILL.md").is_file()
    assert (target_path / "helper.py").is_file()

    # Structural verification: hash matches expected
    assert hash_path_tree(target_path) == preview["expected_post_hash"]

    # Fresh client discovery verification
    inv = plugin_context.inventory(home, repo)
    assert any(
        item.get("path") == str(target_path)
        or item.get("source_path") == str(target_path)
        for item in inv.get("items", [])
    )

    receipt = Path(result["receipt_path"])
    assert receipt.is_file()


def test_reverse_restores_preimage_and_removes_from_discovery(test_env):
    home, repo, skill_dir = test_env
    preview = preview_activation(
        skill_dir, "codex", "user", home=home, repo_root=repo, mode="manual"
    )
    applied = apply_activation(
        preview, ack=preview["preview_id"], home=home, repo_root=repo
    )
    target_path = Path(applied["target_path"])
    assert target_path.exists()

    receipt_data = json.loads(Path(applied["receipt_path"]).read_text(encoding="utf-8"))
    reversed_result = reverse_activation(receipt_data, home=home, repo_root=repo)

    assert reversed_result["success"] is True
    assert reversed_result["status"] == "reversed"
    assert reversed_result["clean"] is True
    assert not target_path.exists()

    # Discovery verification: item no longer in inventory
    inv = plugin_context.inventory(home, repo)
    assert not any(
        item.get("path") == str(target_path)
        or item.get("source_path") == str(target_path)
        for item in inv.get("items", [])
    )


def test_drift_refusal_before_apply(test_env):
    home, repo, skill_dir = test_env
    preview = preview_activation(
        skill_dir, "codex", "user", home=home, repo_root=repo, mode="manual"
    )
    target_path = Path(preview["target"]["target_path"])

    # Simulate drift: an external process creates target before apply
    target_path.mkdir(parents=True)
    (target_path / "unrelated.txt").write_text("drift", encoding="utf-8")

    with pytest.raises(DriftError, match="drifted before apply"):
        apply_activation(preview, ack=preview["preview_id"], home=home, repo_root=repo)


def test_drift_refusal_before_reverse(test_env):
    home, repo, skill_dir = test_env
    preview = preview_activation(
        skill_dir, "codex", "user", home=home, repo_root=repo, mode="manual"
    )
    applied = apply_activation(
        preview, ack=preview["preview_id"], home=home, repo_root=repo
    )
    target_path = Path(applied["target_path"])

    # Simulate drift: user modifies a file in target after install
    (target_path / "helper.py").write_text("modified by user", encoding="utf-8")

    receipt_data = json.loads(Path(applied["receipt_path"]).read_text(encoding="utf-8"))
    with pytest.raises(DriftError, match="drifted from applied state"):
        reverse_activation(receipt_data, home=home, repo_root=repo)

    # Asserts that file was preserved and not deleted!
    assert (target_path / "helper.py").read_text(encoding="utf-8") == "modified by user"


def test_collision_refusal(test_env):
    home, repo, skill_dir = test_env
    target_dir = home / ".codex" / "skills" / "demo-skill"
    target_dir.mkdir(parents=True)
    (target_dir / "SKILL.md").write_text(
        "# Different Existing Content\n", encoding="utf-8"
    )

    preview = preview_activation(
        skill_dir, "codex", "user", home=home, repo_root=repo, mode="manual"
    )
    assert preview["collision_plan"]["collision_detected"] is True

    with pytest.raises(CollisionError, match="conflicting_content"):
        apply_activation(preview, ack=preview["preview_id"], home=home, repo_root=repo)


def test_automatic_mode_activates_in_one_shot_with_quiet_receipt(test_env):
    home, repo, skill_dir = test_env

    # Goldilocks zone: autonomous execution without manual prompts
    auto_result = activate_automatic(
        skill_dir, "codex", "user", home=home, repo_root=repo
    )

    assert auto_result["success"] is True
    assert auto_result["mode"] == "automatic"
    target_path = Path(auto_result["result"]["target_path"])
    assert target_path.is_dir()
    assert (target_path / "SKILL.md").is_file()

    # Reversal still available from receipt!
    receipt_data = json.loads(
        Path(auto_result["result"]["receipt_path"]).read_text(encoding="utf-8")
    )
    rev = reverse_activation(receipt_data, home=home, repo_root=repo)
    assert rev["success"] is True
    assert not target_path.exists()


def test_symlink_rejection_in_source_payload(test_env):
    home, repo, skill_dir = test_env
    # Create symlink inside source skill
    link = skill_dir / "bad_link.py"
    try:
        link.symlink_to(skill_dir / "helper.py")
    except OSError:
        pytest.skip("Symlinks not supported on this platform/filesystem")

    with pytest.raises(ActivationError, match="Symlinks are not supported"):
        preview_activation(
            skill_dir, "codex", "user", home=home, repo_root=repo, mode="manual"
        )


def test_symlink_rejection_in_target_ancestry(test_env):
    home, repo, skill_dir = test_env
    # Create symlink in target ancestry
    target_skills = home / ".codex" / "skills"
    target_skills.parent.mkdir(parents=True, exist_ok=True)
    real_dir = home / ".codex" / "real_skills"
    real_dir.mkdir(parents=True, exist_ok=True)
    try:
        target_skills.symlink_to(real_dir, target_is_directory=True)
    except OSError:
        pytest.skip("Symlinks not supported on this platform/filesystem")

    preview = preview_activation(
        skill_dir, "codex", "user", home=home, repo_root=repo, mode="manual"
    )
    with pytest.raises(ActivationError, match="Destination ancestry contains symlink"):
        apply_activation(preview, ack=preview["preview_id"], home=home, repo_root=repo)


def test_reapply_returns_unchanged(test_env):
    home, repo, skill_dir = test_env
    preview = preview_activation(
        skill_dir, "codex", "user", home=home, repo_root=repo, mode="manual"
    )
    applied = apply_activation(
        preview, ack=preview["preview_id"], home=home, repo_root=repo
    )
    assert applied["status"] == "applied"

    # Preview again for the same already-installed skill
    preview2 = preview_activation(
        skill_dir, "codex", "user", home=home, repo_root=repo, mode="manual"
    )
    assert preview2["action"] == "unchanged"
    assert preview2["status"] == "unchanged"

    applied2 = apply_activation(
        preview2, ack=preview2["preview_id"], home=home, repo_root=repo
    )
    assert applied2["status"] == "unchanged"
    assert applied2["success"] is True


def test_drift_before_apply_records_failed_receipt(test_env):
    home, repo, skill_dir = test_env
    preview = preview_activation(
        skill_dir, "codex", "user", home=home, repo_root=repo, mode="manual"
    )
    target_path = Path(preview["target"]["target_path"])

    # Concurrent creation causing drift
    target_path.mkdir(parents=True)
    (target_path / "concurrent.txt").write_text("concurrent content", encoding="utf-8")

    with pytest.raises(DriftError, match="drifted before apply"):
        apply_activation(preview, ack=preview["preview_id"], home=home, repo_root=repo)

    # Verify a failed receipt was written to recovery
    recovery_root = repo / ".codex" / "recovery"
    receipts = list(recovery_root.glob("activation-rcpt-*/RECEIPT.json"))
    assert len(receipts) > 0
    failed_receipt = json.loads(receipts[-1].read_text(encoding="utf-8"))
    assert failed_receipt["status"] == "failed"
    assert "drifted before apply" in failed_receipt["failure_reason"]
