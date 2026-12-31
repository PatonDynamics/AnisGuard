import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ui"))

from check_updates import check_updates  # noqa: E402


def _status_path(home):
    return home / ".anisguard" / "update_status.json"


def test_symlink_destination_is_refused_without_changing_target(
    tmp_path, monkeypatch, capsys
):
    home = tmp_path / "home"
    status_path = _status_path(home)
    status_path.parent.mkdir(parents=True)
    sentinel = tmp_path / "sentinel.json"
    original = b'{"owner":"preserve me"}\n'
    sentinel.write_bytes(original)
    status_path.symlink_to(sentinel)
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(home))
    monkeypatch.delenv("ANISGUARD_STATE_DIR", raising=False)

    check_updates()

    assert sentinel.read_bytes() == original
    assert status_path.is_symlink()
    assert status_path.resolve() == sentinel
    assert (
        "Refusing to replace non-regular update status file" in capsys.readouterr().err
    )


def test_hardlinked_destination_is_replaced_without_changing_other_link(
    tmp_path, monkeypatch
):
    home = tmp_path / "home"
    status_path = _status_path(home)
    status_path.parent.mkdir(parents=True)
    sentinel = tmp_path / "sentinel.json"
    original = b'{"owner":"preserve me"}\n'
    sentinel.write_bytes(original)
    status_path.hardlink_to(sentinel)
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(home))
    monkeypatch.delenv("ANISGUARD_STATE_DIR", raising=False)

    check_updates()

    assert sentinel.read_bytes() == original
    assert status_path.stat().st_ino != sentinel.stat().st_ino
    assert json.loads(status_path.read_text(encoding="utf-8")) == {
        "status": "up_to_date",
        "warnings": [],
        "last_checked": "",
    }


def test_regular_destination_receives_valid_status_json(tmp_path, monkeypatch):
    home = tmp_path / "home"
    config_dir = home / ".gemini" / "config"
    config_dir.mkdir(parents=True)
    status_path = _status_path(home)
    status_path.parent.mkdir()
    status_path.write_text("old status", encoding="utf-8")
    legacy_status = config_dir / "update_status.json"
    legacy_status.write_bytes(b"existing status\n")
    (config_dir / "config.json").write_text(
        json.dumps({"userSettings": {"useAiCredits": False}}), encoding="utf-8"
    )
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(home))
    monkeypatch.delenv("ANISGUARD_STATE_DIR", raising=False)

    check_updates()

    assert legacy_status.read_bytes() == b"existing status\n"
    assert json.loads(status_path.read_text(encoding="utf-8")) == {
        "status": "warning",
        "warnings": [
            "AI Credits are currently disabled in config.json. "
            "Paid models may fail to load."
        ],
        "last_checked": "",
    }
