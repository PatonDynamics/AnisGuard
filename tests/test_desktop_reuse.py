import sys
import types

import pytest

import server as srv


def test_desktop_window_can_reuse_live_backend_without_starting_another(
    monkeypatch, tmp_path
):
    created = []
    started = []
    fake_webview = types.SimpleNamespace(
        screens=[],
        create_window=lambda **kwargs: created.append(kwargs),
        start=lambda **kwargs: started.append(kwargs),
    )
    monkeypatch.setitem(sys.modules, "webview", fake_webview)
    monkeypatch.setattr(srv, "state_dir", lambda: str(tmp_path))
    monkeypatch.setattr(srv.launch_readiness, "probe_backend", lambda *_args: "ready")

    def unexpected_thread(*_args, **_kwargs):
        pytest.fail("reuse mode must not start a second backend thread")

    monkeypatch.setattr(srv.threading, "Thread", unexpected_thread)

    srv.run_desktop(port=9123, mode="app", start_backend_server=False)

    assert len(created) == 1
    assert srv.DESKTOP_APP_MODE is True
    assert created == [
        {
            "title": "AnisGuard  ·  Workspace Shield Pro",
            "url": "http://127.0.0.1:9123",
            "width": 1180,
            "height": 840,
            "min_size": (760, 560),
            "resizable": True,
            "background_color": "#0d0f14",
        }
    ]
    assert started == [
        {"private_mode": False, "storage_path": str(tmp_path / "webview-data")}
    ]
