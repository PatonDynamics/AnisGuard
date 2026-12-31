"""Optional CLI effects, identity drift and actual HTTP permission boundaries."""

import hashlib
import io
import json
import tarfile

import pytest

from anisguard.platform import antigravity_cli as cli
from tests import test_liaison_http as http_fixtures

backend = http_fixtures.backend
_request = http_fixtures._request


@pytest.fixture
def artifact(tmp_path, monkeypatch):
    content = b"inert test executable bytes"
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w:gz") as archive:
        info = tarfile.TarInfo("antigravity")
        info.size = len(content)
        archive.addfile(info, io.BytesIO(content))
    data = payload.getvalue()
    monkeypatch.setattr(cli, "supported", lambda: True)
    monkeypatch.setattr(cli, "BINARY_BYTES", len(content))
    monkeypatch.setattr(cli, "BINARY_SHA256", hashlib.sha256(content).hexdigest())
    monkeypatch.setattr(cli, "PAYLOAD_SHA512", hashlib.sha512(data).hexdigest())

    def response(*_args, **_kwargs):
        stream = io.BytesIO(data)
        stream.url = cli.URL
        return stream

    monkeypatch.setattr(cli.urllib.request, "urlopen", response)
    return tmp_path, content


def test_reviewed_install_refuses_replacement_and_keeps_receipt(artifact):
    root, content = artifact
    preview = cli.install_preview(root)
    assert not cli.binary(root).exists()
    result = cli.install(root, preview["preview_id"])
    assert result["binary_verified"] and not result["enabled"]
    assert cli.binary(root).read_bytes() == content
    receipt = cli.binary(root).parent / "install-receipt.json"
    assert json.loads(receipt.read_text())["state"] == "installed_hash_verified"
    cli.binary(root).write_bytes(b"owner replacement")
    with pytest.raises(ValueError, match="differs"):
        cli.install(root, preview["preview_id"])
    assert cli.binary(root).read_bytes() == b"owner replacement"


def test_bad_payload_preserves_pending_receipt_and_never_publishes(
    artifact, monkeypatch
):
    root, _ = artifact
    monkeypatch.setattr(cli, "PAYLOAD_SHA512", "0" * 128)
    preview = cli.install_preview(root)
    with pytest.raises(ValueError, match="checksum"):
        cli.install(root, preview["preview_id"])
    assert not cli.binary(root).exists()
    with pytest.raises(ValueError, match="receipt"):
        cli.install(root, preview["preview_id"])


def test_stale_preview_and_linked_directory_refuse_before_download(artifact):
    root, _ = artifact
    with pytest.raises(ValueError, match="fresh preview"):
        cli.install(root, "wrong-preview")
    (root / ".agents").symlink_to(root, target_is_directory=True)
    with pytest.raises(ValueError, match="Linked"):
        cli.install_preview(root)


def test_disabled_probe_never_starts_process(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Disabled option started a subprocess")

    monkeypatch.setattr(cli.subprocess, "run", forbidden)
    with pytest.raises(ValueError, match="Enable"):
        cli.probe(tmp_path, False)
    assert not (tmp_path / ".agents").exists()


def test_changed_binary_refuses_execution(artifact, monkeypatch):
    root, content = artifact
    path = cli.binary(root)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"x" * len(content))
    monkeypatch.setattr(cli.shutil, "which", lambda _name: "/usr/bin/bwrap")
    with pytest.raises(ValueError, match="hash changed"):
        cli.probe(root, True)


def test_option_http_auth_strict_types_stale_state_and_disable(backend):
    platform, _, _, _, _, state = backend
    path = "/api/antigravity-cli"
    code, result = _request(backend, path)
    if platform == "powershell":
        assert code == 501 and result["supported"] is False
        return
    assert code == 200 and result["enabled"] is False
    (state / "config.json").write_text(json.dumps({"owner-key": "retained"}))
    body = {"enabled": True, "expected_enabled": False}
    assert _request(backend, path + "/option", body, token=False)[0] == 403
    assert _request(backend, path + "/option", {"enabled": "yes"})[0] == 400
    assert _request(backend, path + "/option", body)[1]["enabled"] is True
    assert json.loads((state / "config.json").read_text())["owner-key"] == "retained"
    assert _request(backend, path + "/option", body)[0] == 400
    assert (
        _request(
            backend, path + "/option", {"enabled": False, "expected_enabled": True}
        )[1]["enabled"]
        is False
    )
    assert _request(backend, path + "/probe", {})[0] == 400
    assert _request(backend, path + "/connection", {})[0] == 400


def test_metadata_parser_withholds_unrelated_account_data_and_rejects_bad_quota():
    assert cli._catalogue(
        "account@example.com\tprivate\ngemini-4-argon-medium\tArgon\n"
    ) == [{"id": "gemini-4-argon-medium", "label": "Argon"}]
    single_quota = (
        "Gemini 4 Argon\tGemini 4 Argon Weekly Limit\t71%\t2026-10-25T00:44:47Z\n"
    )
    multi_quota = (
        single_quota
        + "Gemini 4 Carbon\tGemini 4 Carbon Weekly Limit\t88%\t2026-11-30T00:00:00Z\n"
        + "Gemini 4 Neon\tGemini 4 Neon Daily Limit\t100%\t2026-11-29T00:00:00Z\n"
    )
    parsed = cli._quotas("account@example.com\tsecret\n" + multi_quota)
    assert [row["remaining_percent"] for row in parsed] == [71, 88, 100]
    assert [row["group"] for row in parsed] == [
        "Gemini 4 Argon",
        "Gemini 4 Carbon",
        "Gemini 4 Neon",
    ]
    for text in [
        single_quota.replace("71%", "171%"),
        single_quota.replace("2026-10-25T00:44:47Z", "bad-date"),
        "no quota",
    ]:
        with pytest.raises(ValueError):
            cli._quotas(text)


def test_disabled_connection_probe_never_starts_process(tmp_path, monkeypatch):
    monkeypatch.setattr(
        cli.subprocess, "run", lambda *a, **k: pytest.fail("disabled metadata started")
    )
    with pytest.raises(ValueError, match="Enable"):
        cli.connection_probe(tmp_path, False)
