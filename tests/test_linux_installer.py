"""Linux app-directory preservation, collision, failure and receipt reversal checks."""

import json
from pathlib import Path

import pytest

from scripts import linux_install_transaction as installer


@pytest.fixture
def paths(tmp_path):
    source = tmp_path / "release"
    (source / "scripts").mkdir(parents=True)
    (source / "Create-Desktop-Shortcuts.sh").write_text("#!/bin/sh\nexit 0\n")
    (source / "Create-Desktop-Shortcuts.sh").chmod(0o755)
    (source / "Workspace-Shield-Pro.sh").write_text("#!/bin/sh\nexit 0\n")
    (source / "scripts/helper.py").write_text("print('runtime')\n")
    (source / "generation.txt").write_text("candidate")
    install = tmp_path / "data/anisguard"
    backups = tmp_path / "data/anisguard-upgrade-backups"
    return source, install, backups


def test_first_install_and_reverse_preserve_candidate_and_separate_state(paths):
    source, install, backups = paths
    personal = install.parent / "personal-settings.json"
    personal.parent.mkdir()
    personal.write_text('{"keep":"private"}')
    receipt = installer.install_application(*paths)
    payload = json.loads(receipt.read_text())
    assert payload["status"] == "complete"
    assert (install / "Workspace-Shield-Pro.sh").stat().st_mode & 0o111
    displaced = installer.reverse_application(receipt)
    assert not install.exists()
    assert (displaced / "generation.txt").read_text() == "candidate"
    assert personal.read_text() == '{"keep":"private"}'
    assert source.is_dir() and backups.is_dir()


def test_repeated_upgrades_use_distinct_direct_backup_targets(paths):
    source, install, _ = paths
    install.mkdir(parents=True)
    (install / "generation.txt").write_text("old")
    (install / "user-note.txt").write_text("mixed user content")
    first = installer.install_application(*paths)
    (source / "generation.txt").write_text("newer")
    second = installer.install_application(*paths)
    first_receipt, second_receipt = [
        json.loads(path.read_text()) for path in (first, second)
    ]
    assert first_receipt["previous"] != second_receipt["previous"]
    assert (Path(first_receipt["previous"]) / "generation.txt").read_text() == "old"
    assert (
        Path(first_receipt["previous"]) / "user-note.txt"
    ).read_text() == "mixed user content"
    assert (
        Path(second_receipt["previous"]) / "generation.txt"
    ).read_text() == "candidate"
    installer.reverse_application(second)
    assert (install / "generation.txt").read_text() == "candidate"
    installer.reverse_application(first)
    assert (install / "user-note.txt").read_text() == "mixed user content"
    with pytest.raises(RuntimeError, match="completed Linux install receipt"):
        installer.reverse_application(first)


def test_interrupted_stage_move_restores_prior_app_and_retains_recovery(
    paths, monkeypatch
):
    _, install, backups = paths
    install.mkdir(parents=True)
    (install / "user-note.txt").write_text("protected")
    original = installer._move

    def interrupted(source, target):
        if source.name.startswith(".anisguard-install-"):
            raise RuntimeError("injected stage move interruption")
        original(source, target)

    monkeypatch.setattr(installer, "_move", interrupted)
    with pytest.raises(RuntimeError, match="stage move interruption"):
        installer.install_application(*paths)
    assert (install / "user-note.txt").read_text() == "protected"
    receipt = json.loads(next(backups.glob("Install-AnisGuard-*.json")).read_text())
    assert receipt["status"] == "rolled_back"
    assert Path(receipt["stage"]).is_dir()


def test_changed_install_refuses_reverse_without_moving_bytes(paths):
    _, install, backups = paths
    receipt = installer.install_application(*paths)
    (install / "user-added.txt").write_text("new owner work")
    with pytest.raises(RuntimeError, match="inventory drift"):
        installer.reverse_application(receipt)
    assert (install / "user-added.txt").read_text() == "new owner work"
    assert not list(backups.glob("Reversed-AnisGuard-*"))
    assert json.loads(receipt.read_text())["status"] == "complete"


def test_release_change_during_copy_refuses_before_prior_app_move(paths, monkeypatch):
    source, install, backups = paths
    install.mkdir(parents=True)
    (install / "user-note.txt").write_text("protected")
    original = installer.shutil.copytree

    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        (source / "generation.txt").write_text("producer drift")
        return result

    monkeypatch.setattr(installer.shutil, "copytree", changed)
    with pytest.raises(RuntimeError, match="inventory drift"):
        installer.install_application(*paths)
    assert (install / "user-note.txt").read_text() == "protected"
    assert not list(backups.glob("AnisGuard-*"))
    with pytest.raises(RuntimeError, match="Unfinished installation"):
        installer.install_application(*paths)


def test_foreign_backup_target_refuses_no_merge(paths):
    _, install, backups = paths
    install.mkdir(parents=True)
    backups.mkdir(parents=True)
    target = backups / "occupied"
    target.mkdir()
    (target / "foreign.txt").write_text("preserve")
    with pytest.raises(RuntimeError, match="Non-merging move"):
        installer._move(install, target)
    assert install.is_dir()
    assert (target / "foreign.txt").read_text() == "preserve"


def test_symlinked_source_and_private_checkout_refuse_before_install(paths):
    source, install, _ = paths
    (source / "linked.txt").symlink_to(source / "generation.txt")
    with pytest.raises(RuntimeError, match="Unsupported or linked"):
        installer.install_application(*paths)
    assert not install.exists()
    (source / "linked.txt").unlink()
    (source / ".git").mkdir()
    with pytest.raises(RuntimeError, match="private checkout"):
        installer.install_application(*paths)
    assert not install.exists()


def test_old_install_symlinks_and_unknown_files_survive_upgrade_reverse(paths):
    _, install, _ = paths
    install.mkdir(parents=True)
    (install / "user-note.txt").write_text("protected")
    (install / "link.txt").symlink_to("user-note.txt")
    receipt = installer.install_application(*paths)
    installer.reverse_application(receipt)
    assert (install / "link.txt").is_symlink()
    assert (install / "link.txt").read_text() == "protected"


def test_receipt_drift_refuses_state_transition(paths):
    _, _, backups = paths
    backups.mkdir(parents=True)
    path = backups / "receipt.json"
    receipt = {"status": "pending"}
    digest = installer._save(path, receipt, None)
    path.write_text('{"status":"owner change"}')
    with pytest.raises(RuntimeError, match="receipt drift"):
        installer._save(path, {"status": "complete"}, digest)
    assert path.read_text() == '{"status":"owner change"}'


def test_process_interruption_between_prior_move_and_receipt_update_recovers(paths):
    _, install, _ = paths
    install.mkdir(parents=True)
    (install / "owner.txt").write_text("protected")
    receipt_path, receipt, _ = installer._prepare(*paths)
    installer._move(install, Path(receipt["previous"]))
    # Simulate process death before the prior_moved receipt update.
    assert json.loads(receipt_path.read_text())["status"] == "prepared"
    installer.recover_application(receipt_path)
    assert (install / "owner.txt").read_text() == "protected"
    assert Path(receipt["stage"]).is_dir()
    assert json.loads(receipt_path.read_text())["status"] == "rolled_back"


def test_process_interruption_after_new_app_move_recovers_without_fake_acceptance(
    paths,
):
    _, install, _ = paths
    install.mkdir(parents=True)
    (install / "owner.txt").write_text("protected")
    receipt_path, receipt, receipt_hash = installer._prepare(*paths)
    installer._move(install, Path(receipt["previous"]))
    receipt["status"] = "prior_moved"
    installer._save(receipt_path, receipt, receipt_hash)
    installer._move(Path(receipt["stage"]), install)
    installer.recover_application(receipt_path)
    assert (install / "owner.txt").read_text() == "protected"
    assert json.loads(receipt_path.read_text())["status"] == "reversed"
    assert (
        Path(receipt["backups"])
        / f"Reversed-AnisGuard-{receipt['id']}"
        / "generation.txt"
    ).read_text() == "candidate"


def test_reverse_needs_recorded_app_bytes_without_reopening_producer_source(paths):
    source, install, _ = paths
    receipt = installer.install_application(*paths)
    # The original extracted producer may later become a private working checkout.
    (source / ".git").mkdir()
    installer.reverse_application(receipt)
    assert not install.exists()
    assert (source / ".git").is_dir()


@pytest.mark.parametrize(
    "interruption", ["before_move", "after_candidate_move", "after_previous_restore"]
)
def test_reverse_process_interruption_recovers_matching_app_and_retains_candidate(
    paths, monkeypatch, interruption
):
    _, install, backups = paths
    install.mkdir(parents=True)
    (install / "owner.txt").write_text("protected")
    receipt_path = installer.install_application(*paths)
    original = installer._move

    def interrupted(source, target):
        if interruption == "before_move":
            raise KeyboardInterrupt("process interrupted before candidate move")
        original(source, target)
        if (
            interruption == "after_candidate_move"
            and target.name.startswith("Reversed-AnisGuard-")
        ) or (interruption == "after_previous_restore" and target == install):
            raise KeyboardInterrupt("process interrupted after app move")

    monkeypatch.setattr(installer, "_move", interrupted)
    with pytest.raises(KeyboardInterrupt, match="process interrupted"):
        installer.reverse_application(receipt_path)
    assert json.loads(receipt_path.read_text())["status"] == "reverse_pending"
    monkeypatch.setattr(installer, "_move", original)
    installer.recover_application(receipt_path)
    receipt = json.loads(receipt_path.read_text())
    assert receipt["status"] == "reversed"
    assert (install / "owner.txt").read_text() == "protected"
    assert (
        backups / f"Reversed-AnisGuard-{receipt['id']}" / "generation.txt"
    ).read_text() == "candidate"


def test_first_install_reverse_interruption_recovers_absent_app_binding(
    paths, monkeypatch
):
    _, install, backups = paths
    receipt_path = installer.install_application(*paths)
    original = installer._move

    def interrupted(source, target):
        original(source, target)
        raise KeyboardInterrupt("process interrupted after candidate move")

    monkeypatch.setattr(installer, "_move", interrupted)
    with pytest.raises(KeyboardInterrupt):
        installer.reverse_application(receipt_path)
    monkeypatch.setattr(installer, "_move", original)
    installer.recover_application(receipt_path)
    receipt = json.loads(receipt_path.read_text())
    assert receipt["status"] == "reversed"
    assert not install.exists()
    assert (
        backups / f"Reversed-AnisGuard-{receipt['id']}" / "generation.txt"
    ).read_text() == "candidate"
