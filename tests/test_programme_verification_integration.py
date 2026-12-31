"""Current engineering checks flow through the real programme API and views."""

import copy
import json

from anisguard.platform import guided_journey
from scripts import generate_capability_docs, package_release
from tests import test_liaison_http as http_fixtures
from tests.programme_fixture import write_programme_fixture
from tests.test_deployment_http import srv as test_server

backend = http_fixtures.backend

FORMAT_PATHS = (
    "anisguard/controller/context_controller_intent.py",
    "scripts/export_public_source.py",
    "scripts/generate_capability_docs.py",
    "tests/programme_fixture.py",
    "tests/test_native_runtime_boundaries.py",
    "tests/test_source_export.py",
)


def _engineering_sources(root):
    for relative in FORMAT_PATHS:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("VALUE = 1\n", encoding="utf-8")
    (root / "pyproject.toml").write_text(
        "[tool.ruff]\nline-length = 79\n", encoding="utf-8"
    )


def _states(report):
    return {gate["id"]: gate["status"] for gate in report["gates"]}


def test_real_programme_refresh_remeasures_without_rewriting_history(
    tmp_path, monkeypatch, backend
):
    if backend[0] != "python":
        status, report = http_fixtures._request(backend, "/api/programme")
        assert status == 501 and report["success"] is False
        return
    root = tmp_path / "verification-runtime"
    ledger = write_programme_fixture(root)
    tracker = ledger["completion_programme"]["progress_tracking"]
    tracker["work_log"][-1]["remaining_acceptance"] = (
        "Five formatter failures and exporter complexity 47 remain at this milestone."
    )
    ledger_path = root / "capability_ledger.json"
    ledger_path.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")
    protected = ledger_path.read_bytes()
    acceptance = copy.deepcopy(tracker["metric"])
    _engineering_sources(root)
    monkeypatch.setattr(test_server, "_base_dir", lambda: str(root))
    monkeypatch.setattr(generate_capability_docs, "ROOT", root)

    status, report = http_fixtures._request(backend, "/api/programme")
    assert status == 200, report
    first = report["current_verification"]
    assert _states(first) == {
        "step3_format": "passed",
        "step3_exporter_complexity": "passed",
    }
    rendered = "\n".join(
        generate_capability_docs.render_progress_tracking(
            ledger["completion_programme"], ledger["tasks"]
        )
    )
    assert "Current engineering verification" in rendered
    assert "Remaining at this milestone: Five formatter failures" in rendered
    assert "Remaining acceptance:" not in rendered
    assert all(gate["title"] in rendered for gate in first["gates"])
    assert all(gate["fingerprint"] not in rendered for gate in first["gates"])

    changed = root / "tests/programme_fixture.py"
    changed.write_text("VALUE=  2\n", encoding="utf-8")
    status, drifted = http_fixtures._request(backend, "/api/programme")
    assert status == 200, drifted
    assert _states(drifted["current_verification"])["step3_format"] == "failed"
    # Generated definitions are portable; local observations change independently.
    assert rendered == "\n".join(
        generate_capability_docs.render_progress_tracking(
            ledger["completion_programme"], ledger["tasks"]
        )
    )
    assert drifted["progress"]["metric"] == report["progress"]["metric"]
    changed.write_text("VALUE = 2\n", encoding="utf-8")
    restored = guided_journey.build_programme(root)
    assert _states(restored["current_verification"])["step3_format"] == "passed"
    assert (
        restored["progress"]["work_log"][-1]["remaining_acceptance"]
        == tracker["work_log"][-1]["remaining_acceptance"]
    )
    assert ledger_path.read_bytes() == protected
    assert (
        json.loads(protected)["completion_programme"]["progress_tracking"]["metric"]
        == acceptance
    )
    assert (
        "anisguard/platform/programme_verification.py" in package_release.COMMON_FILES
    )
