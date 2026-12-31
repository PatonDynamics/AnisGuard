"""Focused safety tests for global PDGD isolation [C2] and corrupt-JSON recovery [C7]."""

from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import unified_learning  # noqa: E402


def _make_repo(root: Path) -> Path:
    (root / ".agents" / "working").mkdir(parents=True, exist_ok=True)
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "src" / "app.py").write_text("def run():\n    return 1\n", encoding="utf-8")
    (root / "src" / "other.py").write_text(
        "def aux():\n    return 2\n", encoding="utf-8"
    )
    return root


def test_pytest_isolates_global_pdgd_path_from_real_home(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path / "repo")
    resolved_global = unified_learning.global_prior_path()
    real_home_global = (
        Path.home() / ".anisguard" / "learning" / "global_pdgd_prior.json"
    )
    assert resolved_global != real_home_global
    assert not str(resolved_global).startswith(str(Path.home() / ".anisguard"))

    res = unified_learning.record_pdgd_outcome(
        repo,
        winner_features=[[0.8, 0.9, 0.8, 0.9, 0.2, 0.9, 0.6, 0.4]],
        loser_features=[[0.9, 0.1, 0.2, 0.1, 0.7, 0.2, 0.1, 0.1]],
        winner_paths=["src/app.py"],
        loser_paths=["src/other.py"],
        reason="isolation verification",
    )
    assert res["status"] == "recorded"
    assert res["global_prior"]["status"] == "updated"
    assert resolved_global.is_file()


def test_global_prior_path_uses_home_only_when_env_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "fake_home"
    fake_home.mkdir()
    monkeypatch.delenv("ANISGUARD_GLOBAL_PDGD_PATH", raising=False)
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    expected = fake_home / ".anisguard" / "learning" / "global_pdgd_prior.json"
    assert unified_learning.global_prior_path() == expected


@pytest.mark.parametrize(
    "corrupt_bytes",
    [
        b"",
        b"{truncated_json\xff\xfe",
        b"[]",
        b'"just-a-string"',
        b"null",
        b'{"schema_version": 2}',
        b'{"schema_version": true, "path_boosts": {}}',
        b'{"schema_version": 1, "path_boosts": ["wrong-type"]}',
        b'{"schema_version": 1, "tool_priors": {"t": true}}',
        b'{"schema_version": 1, "pdgd_weights": [0.1, null, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7]}',
        b'{"schema_version": 1, "pdgd_weights": [NaN, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7]}',
        b'{"schema_version": 1, "pdgd_updates": "three"}',
        b'{"schema_version": 1, "events": ["not-a-dict"]}',
    ],
)
def test_corrupt_local_state_preserves_bytes_warns_and_survives_save(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    corrupt_bytes: bytes,
) -> None:
    repo = _make_repo(tmp_path / "repo")
    state_file = repo / ".agents" / "working" / unified_learning.STATE_FILENAME
    state_file.write_bytes(corrupt_bytes)

    loaded = unified_learning.load_state(repo)
    err = capsys.readouterr().err

    assert loaded["corrupt_recovered"] is True
    backup_str = loaded["corrupt_backup_path"]
    assert isinstance(backup_str, str) and ".corrupt." in backup_str
    backup = Path(backup_str)
    assert backup.is_file()
    assert backup.suffix == ".json"
    assert backup.name.startswith("unified-learning-v1.corrupt.")
    assert backup.read_bytes() == corrupt_bytes
    assert str(state_file) in err
    assert backup_str in err

    # Next mutation writes clean state without persisting transient keys or destroying backup
    rec = unified_learning.record_feedback(
        repo, paths=["src/app.py"], outcome="helpful", reason="recover test"
    )
    assert rec["status"] == "recorded"
    assert backup.read_bytes() == corrupt_bytes
    persisted = json.loads(state_file.read_text(encoding="utf-8"))
    assert "corrupt_recovered" not in persisted
    assert "corrupt_backup_path" not in persisted
    assert persisted["path_boosts"]["src/app.py"] > 0.0


@pytest.mark.parametrize(
    "corrupt_bytes",
    [
        b"{bad_global\x80",
        b"[1, 2, 3]",
        b'{"schema_version": 1}',
        b'{"schema_version": 1, "pdgd_weights": "bad"}',
        b'{"schema_version": 1, "pdgd_weights": [0.1, true, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7]}',
        b'{"schema_version": 1, "pdgd_weights": [0.3, 0.2, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1], "global_updates": -1}',
        b'{"schema_version": 1, "pdgd_weights": [0.3, 0.2, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1], "history": "bad"}',
    ],
)
def test_corrupt_global_prior_preserves_bytes_and_recovers_on_update(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    corrupt_bytes: bytes,
) -> None:
    repo = _make_repo(tmp_path / "repo")
    prior_file = tmp_path / "learning" / "global_pdgd_prior.json"
    prior_file.parent.mkdir(parents=True, exist_ok=True)
    prior_file.write_bytes(corrupt_bytes)
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_PATH", str(prior_file))
    monkeypatch.delenv("ANISGUARD_GLOBAL_PDGD_DISABLE", raising=False)
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)

    res = unified_learning.update_global_pdgd_prior(
        [0.4] * 8, repo_root=repo, source="corrupt_recovery_test"
    )
    err = capsys.readouterr().err

    assert res["status"] == "updated"
    assert res["corrupt_recovered"] is True
    backup_str = res["corrupt_backup_path"]
    assert isinstance(backup_str, str)
    backup = Path(backup_str)
    assert backup.is_file()
    assert backup.name.startswith("global_pdgd_prior.corrupt.")
    assert backup.read_bytes() == corrupt_bytes
    assert str(prior_file) in err
    assert backup_str in err

    persisted = json.loads(prior_file.read_text(encoding="utf-8"))
    assert persisted["global_updates"] == 1
    assert "corrupt_recovered" not in persisted


def test_status_surfaces_corruption_metadata_once_without_duplicate_backups(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_repo(tmp_path / "repo")
    state_file = repo / ".agents" / "working" / unified_learning.STATE_FILENAME
    state_file.write_bytes(b"{corrupt_local")

    prior_file = tmp_path / "learning" / "global_pdgd_prior.json"
    prior_file.parent.mkdir(parents=True, exist_ok=True)
    prior_file.write_bytes(b"{corrupt_global")
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_PATH", str(prior_file))

    st = unified_learning.status(repo)
    assert st["corrupt_recovered"] is True
    assert Path(st["corrupt_backup_path"]).read_bytes() == b"{corrupt_local"
    assert st["global_pdgd_prior"]["corrupt_recovered"] is True
    assert (
        Path(st["global_pdgd_prior"]["corrupt_backup_path"]).read_bytes()
        == b"{corrupt_global"
    )

    # Exactly one backup per file (status() must not re-read/duplicate backups)
    local_backups = list((repo / ".agents" / "working").glob("*.corrupt.*"))
    global_backups = list(prior_file.parent.glob("*.corrupt.*"))
    assert len(local_backups) == 1
    assert len(global_backups) == 1


def test_corrupt_backup_avoids_overwrite_collisions_in_same_second(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_repo(tmp_path / "repo")
    state_file = repo / ".agents" / "working" / unified_learning.STATE_FILENAME

    class _FixedDatetime(datetime.datetime):
        @classmethod
        def now(cls, tz=None):  # type: ignore[override]
            return datetime.datetime(2026, 12, 1, 2, 30, 0, tzinfo=tz)

    monkeypatch.setattr(unified_learning.datetime, "datetime", _FixedDatetime)

    state_file.write_bytes(b"{first-corrupt")
    first = unified_learning.load_state(repo)
    first_backup = Path(first["corrupt_backup_path"])

    state_file.write_bytes(b"{second-corrupt")
    second = unified_learning.load_state(repo)
    second_backup = Path(second["corrupt_backup_path"])

    assert first_backup != second_backup
    assert first_backup.name == "unified-learning-v1.corrupt.20261201T023000Z.json"
    assert second_backup.name == "unified-learning-v1.corrupt.20261201T023000Z.1.json"
    assert first_backup.read_bytes() == b"{first-corrupt"
    assert second_backup.read_bytes() == b"{second-corrupt"


def test_symlink_learning_files_are_refused_without_following_or_overwriting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _make_repo(tmp_path / "repo")
    outside_target = tmp_path / "outside_secret.json"
    outside_target.write_bytes(b'{"not_learning": true}')

    state_link = repo / ".agents" / "working" / unified_learning.STATE_FILENAME
    state_link.symlink_to(outside_target)

    prior_dir = tmp_path / "learning"
    prior_dir.mkdir()
    prior_link = prior_dir / "global_pdgd_prior.json"
    prior_link.symlink_to(outside_target)
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_PATH", str(prior_link))

    local = unified_learning.load_state(repo)
    global_p = unified_learning.load_global_pdgd_prior()
    err = capsys.readouterr().err

    assert local["corrupt_recovered"] is False
    assert local["corrupt_backup_path"] is None
    assert "symlink" in local["load_error"].lower()
    assert global_p["corrupt_recovered"] is False
    assert global_p["corrupt_backup_path"] is None
    assert "symlink" in global_p["load_error"].lower()
    assert "WARNING" in err
    assert list((repo / ".agents" / "working").glob("*.corrupt.*")) == []
    assert list(prior_dir.glob("*.corrupt.*")) == []
    assert outside_target.read_bytes() == b'{"not_learning": true}'

    with pytest.raises(OSError, match="symlink"):
        unified_learning.record_feedback(repo, paths=["src/app.py"])
    with pytest.raises(OSError, match="symlink"):
        unified_learning.update_global_pdgd_prior([0.4] * 8, repo_root=repo)
    assert outside_target.read_bytes() == b'{"not_learning": true}'


def test_observer_mode_skips_corrupt_backup_disk_writes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _make_repo(tmp_path / "repo")
    state_file = repo / ".agents" / "working" / unified_learning.STATE_FILENAME
    state_file.write_bytes(b"{corrupt_observer")
    prior_file = tmp_path / "learning" / "global_pdgd_prior.json"
    prior_file.parent.mkdir(parents=True, exist_ok=True)
    prior_file.write_bytes(b"{corrupt_prior_observer")
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_PATH", str(prior_file))
    monkeypatch.setenv("ANISGUARD_OBSERVER_MODE", "1")

    local = unified_learning.load_state(repo)
    global_p = unified_learning.load_global_pdgd_prior()
    err = capsys.readouterr().err

    assert local["corrupt_recovered"] is True
    assert local["corrupt_backup_path"] is None
    assert global_p["corrupt_recovered"] is True
    assert global_p["corrupt_backup_path"] is None
    assert "read-only" in err.lower()
    assert state_file.read_bytes() == b"{corrupt_observer"
    assert prior_file.read_bytes() == b"{corrupt_prior_observer"
    assert list((repo / ".agents" / "working").glob("*.corrupt.*")) == []
    assert list(prior_file.parent.glob("*.corrupt.*")) == []


def test_preserves_unknown_json_keys_across_load_and_save(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_repo(tmp_path / "repo")
    state_file = repo / ".agents" / "working" / unified_learning.STATE_FILENAME
    state_payload = {
        "schema_version": 1,
        "path_boosts": {"src/app.py": 0.1},
        "custom_owner_tag": {"keep": 42},
    }
    state_file.write_text(json.dumps(state_payload), encoding="utf-8")

    prior_file = tmp_path / "learning" / "global_pdgd_prior.json"
    prior_file.parent.mkdir(parents=True, exist_ok=True)
    prior_payload = {
        "schema_version": 1,
        "pdgd_weights": list(unified_learning.DEFAULT_PDGD_WEIGHTS),
        "custom_prior_note": "preserve-me",
    }
    prior_file.write_text(json.dumps(prior_payload), encoding="utf-8")
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_PATH", str(prior_file))

    unified_learning.record_feedback(repo, paths=["src/app.py"], outcome="helpful")
    unified_learning.update_global_pdgd_prior([0.5] * 8, repo_root=repo)

    saved_state = json.loads(state_file.read_text(encoding="utf-8"))
    saved_prior = json.loads(prior_file.read_text(encoding="utf-8"))
    assert saved_state["custom_owner_tag"] == {"keep": 42}
    assert saved_prior["custom_prior_note"] == "preserve-me"


def test_unexpected_internal_bugs_propagate_without_swallowing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_repo(tmp_path / "repo")
    state_file = repo / ".agents" / "working" / unified_learning.STATE_FILENAME
    state_file.write_text('{"schema_version": 1}', encoding="utf-8")

    def _boom(_raw, _repo):
        raise TypeError("simulated internal TypeError bug")

    monkeypatch.setattr(unified_learning, "_parse_and_validate_state", _boom)
    with pytest.raises(TypeError, match="simulated internal TypeError bug"):
        unified_learning.load_state(repo)

    prior_file = tmp_path / "learning" / "global_pdgd_prior.json"
    prior_file.parent.mkdir(parents=True, exist_ok=True)
    prior_file.write_text('{"schema_version": 1}', encoding="utf-8")
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_PATH", str(prior_file))

    def _boom_prior(_raw):
        raise NameError("simulated internal NameError bug")

    monkeypatch.setattr(
        unified_learning, "_parse_and_validate_global_prior", _boom_prior
    )
    with pytest.raises(NameError, match="simulated internal NameError bug"):
        unified_learning.load_global_pdgd_prior()


def test_reverse_on_corrupt_files_and_bad_feature_map_entries_stay_safe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_repo(tmp_path / "repo")
    state_file = repo / ".agents" / "working" / unified_learning.STATE_FILENAME
    state_file.write_bytes(b"{corrupt_reverse_local")
    prior_file = tmp_path / "learning" / "global_pdgd_prior.json"
    prior_file.parent.mkdir(parents=True, exist_ok=True)
    prior_file.write_bytes(b"{corrupt_reverse_global")
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_PATH", str(prior_file))

    rev_local = unified_learning.reverse_feedback(repo)
    rev_global = unified_learning.reverse_global_pdgd_prior()

    assert rev_local["status"] == "nothing_to_reverse"
    assert rev_local["corrupt_recovered"] is True
    assert (
        Path(rev_local["corrupt_backup_path"]).read_bytes() == b"{corrupt_reverse_local"
    )
    assert rev_global["status"] == "nothing_to_reverse"
    assert rev_global["corrupt_recovered"] is True
    assert (
        Path(rev_global["corrupt_backup_path"]).read_bytes()
        == b"{corrupt_reverse_global"
    )

    # Malformed feature_map vectors fall back to proxy safely without TypeError
    imp = unified_learning.record_implicit_retrieval_feedback(
        repo,
        retrieved_paths=["src/other.py", "src/app.py"],
        used_paths=["src/app.py"],
        feature_map={
            "src/other.py": [0.1, None, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7],  # type: ignore[list-item]
            "src/app.py": [float("nan")] * 8,
        },
    )
    assert imp["status"] == "recorded"
    assert imp["feature_source"] == "proxy"
