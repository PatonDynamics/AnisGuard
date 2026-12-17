"""Focused tests for generic leak detection and externalized private markers."""

from __future__ import annotations

import json
import os
import zipfile
from pathlib import Path

import pytest

from scripts import check_public_artifacts, package_release


def test_source_does_not_hardcode_personal_markers():
    assert check_public_artifacts.FORBIDDEN_TEXT == ()
    source = Path(check_public_artifacts.__file__).read_text(encoding="utf-8")
    # Ensure personal usernames/phrases stay outside tracked source.
    for retired in (
        "developer",
        "jamie's",
        "hey bro",
        "windows-son-edition",
    ):
        assert retired not in source.lower()


@pytest.mark.parametrize(
    ("payload", "expected_fragment"),
    [
        (b'{"root": "/path/to/your/home/project"}', "/path/to/your/home"),
        (b"url = file:///path/to/your/home/.config/app.toml\n", "/path/to/your/home"),
        (b"export WORK=/path/to/your/home/repo\n", "/path/to/your/home"),
        (b"docs = /path/to/your/home/docs\n", "/path/to/your/home"),
        (b'{"mac": "/path/to/your/home/Workspace"}', "/path/to/your/home"),
        (rb"/path/to/your/home\Documents\secret.txt", r"/path/to/your/home"),
        (b'{"win": "C:\\\\Users\\\\Bob\\\\repo"}', r"C:\\Users\\Bob"),
        (b"path = C:/path/to/your/home/repo\n", "C:/path/to/your/home"),
        (b"wsl = /mnt/c/path/to/your/home/repo\n", "/mnt/c/path/to/your/home"),
        (
            b"-----BEGIN OPENSSH PRIVATE KEY-----\nAAAA\n",
            "-----BEGIN OPENSSH PRIVATE KEY-----",
        ),
    ],
)
def test_generic_personal_leak_detectors_reject_personal_paths_and_keys(
    payload: bytes, expected_fragment: str
):
    problems = check_public_artifacts.check_member(
        "AnisGuard-Release/docs/example.md", payload
    )
    assert any(repr(expected_fragment) in problem for problem in problems)
    assert any("contains private marker" in problem for problem in problems)


@pytest.mark.parametrize(
    "payload",
    [
        b"Run from /path/to/your/checkout or /path/to/your/home/work/repo.\n",
        b"macOS placeholder: /path/to/your/checkout and /path/to/your/home/work.\n",
        rb"Windows placeholders: /path/to/your/home\repo /path/to/your/home\repo /path/to/your/home\App /path/to/your/home\App",
        rb"PowerShell env var: /path/to/your/home\Projects and %USERNAME%",
        b'{"synthetic_transcript": "fixture/path/to/your/home/sessions"}',
        "Keyboard: ↑/↓/PgUp/PgDn/Home/End on dialog\n".encode("utf-8"),
        b'if ($btxt -match "/path/to/your/home") {}',
        b"Placeholder ellipsis: /path/to/your/home and C:\\Users\\...\n",
        b"REST URL: https://example.com/path/to/your/home and api/users/profile\n",
    ],
)
def test_generic_personal_leak_detectors_allow_placeholders_and_benign_text(
    payload: bytes,
):
    assert (
        check_public_artifacts.check_member(
            "AnisGuard-Release/scripts/example.py", payload
        )
        == []
    )


def test_external_markers_file_line_and_json_formats(tmp_path: Path, monkeypatch):
    line_file = tmp_path / "markers.txt"
    line_file.write_text(
        "# Comment line should be ignored\n\n  Custom-Secret-Phrase  \ninternal-codename\n",
        encoding="utf-8",
    )
    assert check_public_artifacts.load_private_markers(line_file) == (
        "Custom-Secret-Phrase",
        "internal-codename",
    )

    json_list = tmp_path / "markers.json"
    json_list.write_text(
        json.dumps(["phrase-one", "PHRASE-ONE", "phrase-two"]),
        encoding="utf-8",
    )
    assert check_public_artifacts.load_private_markers(json_list) == (
        "phrase-one",
        "phrase-two",
    )

    redaction_map = tmp_path / "redaction-map.json"
    redaction_map.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "substitutions": [{"from": "not-auto-forbidden", "to": "example"}],
                "forbidden_markers": ["map-marker-alpha", "map-marker-beta"],
            }
        ),
        encoding="utf-8",
    )
    assert check_public_artifacts.load_private_markers(redaction_map) == (
        "map-marker-alpha",
        "map-marker-beta",
    )

    monkeypatch.setenv(check_public_artifacts.ENV_PRIVATE_MARKERS_FILE, str(line_file))
    zip_path = tmp_path / "candidate.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr(
            "AnisGuard-Release/notes.md", "Contains custom-secret-phrase.\n"
        )
    problems = check_public_artifacts.inspect_archives((zip_path,))
    assert problems == [
        "AnisGuard-Release/notes.md: contains private marker 'Custom-Secret-Phrase'"
    ]

    # Explicit CLI --markers-file overrides environment variable.
    assert (
        check_public_artifacts.main([str(zip_path), "--markers-file", str(json_list)])
        == 0
    )
    assert (
        check_public_artifacts.main([str(zip_path), "--markers-file", str(line_file)])
        == 1
    )


def test_archive_member_path_leaks_are_rejected(tmp_path: Path):
    markers_file = tmp_path / "markers.txt"
    markers_file.write_text("codename-falcon\n", encoding="utf-8")
    zip_path = tmp_path / "candidate.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr("AnisGuard-Release/codename-falcon/data.bin", b"\x00\x01\x02")
        archive.writestr(
            "AnisGuard-Release//path/to/your/home/data.bin", b"\x00\x01\x02"
        )

    problems = check_public_artifacts.inspect_archives(
        (zip_path,), markers_file=markers_file
    )
    assert len(problems) == 2
    assert any("codename-falcon" in problem for problem in problems)
    assert any("/path/to/your/home" in problem for problem in problems)


def test_invalid_external_markers_file_fails_closed(tmp_path: Path):
    missing = tmp_path / "missing.txt"
    with pytest.raises(ValueError, match="existing regular file"):
        check_public_artifacts.load_private_markers(missing)

    directory = tmp_path / "dir"
    directory.mkdir()
    with pytest.raises(ValueError, match="existing regular file"):
        check_public_artifacts.load_private_markers(directory)

    bad_json = tmp_path / "bad.json"
    bad_json.write_text('{"wrong_key": []}', encoding="utf-8")
    with pytest.raises(ValueError, match="forbidden_markers"):
        check_public_artifacts.load_private_markers(bad_json)

    real_file = tmp_path / "real.txt"
    real_file.write_text("secret\n", encoding="utf-8")
    link_file = tmp_path / "link.txt"
    if hasattr(os, "symlink"):
        link_file.symlink_to(real_file)
        with pytest.raises(ValueError, match="existing regular file"):
            check_public_artifacts.load_private_markers(link_file)

    zip_path = tmp_path / "candidate.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr("AnisGuard-Release/server.py", "print('ok')\n")
    assert (
        check_public_artifacts.main([str(zip_path), "--markers-file", str(missing)])
        == 1
    )


def test_package_build_refuses_external_marker_via_env(tmp_path: Path, monkeypatch):
    markers_file = tmp_path / "markers.json"
    markers_file.write_text(json.dumps(["external-only-marker"]), encoding="utf-8")
    monkeypatch.setenv(
        check_public_artifacts.ENV_PRIVATE_MARKERS_FILE, str(markers_file)
    )
    monkeypatch.setattr(package_release, "ROOT", tmp_path)
    monkeypatch.setattr(package_release, "COMMON_FILES", ("server.py",))
    monkeypatch.setattr(package_release, "PLATFORM_FILES", {"linux": ("gem-core",)})
    monkeypatch.setattr(
        package_release, "copy_ui", lambda destination: (destination / "ui").mkdir()
    )
    (tmp_path / "server.py").write_text("TOKEN = 'external-only-marker'\n")
    (tmp_path / "gem-core").write_bytes(
        b"\0".join(package_release.NATIVE_CURRENT_MARKERS)
    )
    output = tmp_path / "candidate.tar.gz"

    with pytest.raises(SystemExit, match="Public export refused"):
        package_release.build("linux", output, profile="public")
    assert not output.exists()
