"""Floating-view UI launch remains behind the existing local station boundary."""

from anisguard.liaison import liaison_activity_launch as launch
from tests.test_liaison_station_http import live_server  # noqa: F401
from tests.test_liaison_station_http import station_http as imported_station_http

station_http = imported_station_http


def test_floating_view_requires_exact_authenticated_request(
    station_http, monkeypatch, tmp_path
):
    seen = []

    def show(repo):
        seen.append(repo)
        return {"repo_scope": repo, "viewer": "ready", "read_only": True}

    monkeypatch.setattr(launch, "show", show)
    payload = {"operation": "viewer", "repo_scope": str(tmp_path)}
    assert station_http(payload, token=False)[0] == 403
    assert station_http(payload, hostname="external.example")[0] == 403
    assert station_http({**payload, "command": "anything"})[0] == 400
    assert not seen
    code, body = station_http(payload)
    assert code == 200
    assert body["station"]["viewer"] == "ready"
    assert seen == [str(tmp_path)]


def test_actual_http_to_native_viewer_under_virtual_display(station_http, tmp_path):
    import os

    import pytest

    if os.environ.get("LIAISON_VIEWER_VIRTUAL_QA") != "1":
        pytest.skip("Opt-in isolated Xvfb integration only")
    payload = {"operation": "viewer", "repo_scope": str(tmp_path)}
    try:
        code, body = station_http(payload)
        assert code == 200, body
        assert body["station"]["viewer"] == "ready"
        code, body = station_http(payload)
        assert code == 200
        assert body["station"]["viewer"] == "show-requested"
        assert list(tmp_path.iterdir()) == []
    finally:
        launch.close_owned_viewers()
