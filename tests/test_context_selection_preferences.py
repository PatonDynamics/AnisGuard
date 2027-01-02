"""Core context preferences over both real backends and reviewed deployers.

PowerShell runs on Linux here; these checks prove adapter behavior, not native
Windows installation, process loading, or host answer use.
"""

import json
import shutil
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

import server
from anisguard.platform import deployment_transaction as transaction
from tests import test_auto_shield_failures as scheduler_fixtures
from tests import test_deployment_http as http_fixtures
from tests import test_deployment_transaction as transaction_fixtures

ROOT = Path(__file__).resolve().parents[1]
backend = http_fixtures.backend
workspace = transaction_fixtures.workspace
linux = scheduler_fixtures.linux
windows = scheduler_fixtures.windows


@pytest.fixture
def preference_backend(backend):
    _, _, _, runtime, _, _ = backend
    for name in ("scripts/settings_state.ps1", "scripts/deployment_transaction.ps1"):
        target = runtime / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    return backend


def post(backend, route, payload):
    _, url, token, _, _, _ = backend
    request = urllib.request.Request(
        url + route,
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "X-AnisGuard-Token": token},
    )
    try:
        response = urllib.request.urlopen(request, timeout=15)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.status, json.load(response)


def get_readback(backend, project):
    _, url, _, _, _, _ = backend
    request = url + "/api/settings-state?dir=" + urllib.parse.quote(str(project))
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


@pytest.mark.parametrize("route", ["/api/save-local-preferences", "/api/save-config"])
def test_policy_save_clear_reopen_and_invalid_refusal(preference_backend, route):
    _, _, _, _, project, state = preference_backend
    config = state / "config.json"
    config.write_text(json.dumps({"owner_setting": "preserve", "cb-rotate": False}))
    project_before = transaction_fixtures.files(project)
    status, payload = post(
        preference_backend,
        route,
        {
            "slider-context": "0",
            "evidence-selection-mode": "auto",
            "continuity-packet-bytes": 8192,
        },
    )
    assert status == 200, payload
    assert payload["side_effects"] == "preference_store_only"
    saved = json.loads(config.read_text())
    assert saved["owner_setting"] == "preserve"
    assert saved["slider-context"] == "0"
    assert saved["evidence-selection-mode"] == "auto"
    assert saved["continuity-packet-bytes"] == "8192"
    readback = get_readback(preference_backend, project)
    assert readback["saved"]["values"]["continuity_packet_max_bytes"] == 8192
    assert readback["saved"]["evidence_policy"]["continuity_source"] == "explicit"
    assert not readback["client_loaded"]
    assert transaction_fixtures.files(project) == project_before

    status, payload = post(preference_backend, route, {"continuity-packet-bytes": None})
    assert status == 200, payload
    assert "continuity-packet-bytes" not in json.loads(config.read_text())
    reopened = get_readback(preference_backend, project)
    assert reopened["saved"]["values"]["continuity_packet_max_bytes"] == 4096
    assert (
        reopened["saved"]["evidence_policy"]["continuity_source"]
        == "legacy_min_evidence_and_sampler"
    )
    before = config.read_bytes()
    for invalid in (
        {"evidence-selection-mode": "AUTO"},
        {"evidence-selection-mode": None},
        {"evidence-selection-mode": True},
        {"continuity-packet-bytes": True},
        {"continuity-packet-bytes": 1024.0},
        {"continuity-packet-bytes": 1023},
        {"continuity-packet-bytes": 65537},
        {"continuity-packet-bytes": "1024; injected"},
    ):
        status, payload = post(preference_backend, route, invalid)
        assert status == 400, (invalid, payload)
        assert config.read_bytes() == before
    assert transaction_fixtures.files(project) == project_before


@pytest.mark.parametrize("platform", ["linux", "powershell"])
def test_reviewed_policy_apply_clear_and_reverse(workspace, platform):
    if platform == "powershell" and not shutil.which("pwsh"):
        pytest.skip("PowerShell unavailable")
    root, repo, _, config, _ = workspace
    shield = repo / ".agents/shield_config.json"
    shield.write_text(
        json.dumps(
            {
                "owner_setting": "preserve",
                "context_limit_percent": 75,
                "evidence_selection_mode": "pinned",
                "continuity_packet_max_bytes": 8192,
            }
        )
    )
    before = transaction_fixtures.files(root)
    config.update(
        {
            "slider-context": "0",
            "evidence-selection-mode": "auto",
            "continuity-packet-bytes": "4096",
        }
    )

    def command(target, keywords, selection, saved, values, firewall):
        if platform == "linux":
            return server._deployment_command(
                target, keywords, selection, saved, values, firewall
            )
        return [
            shutil.which("pwsh"),
            "-NoProfile",
            "-File",
            str(ROOT / "scripts" / "windows" / "Deploy-Shield.ps1"),
            "-TargetDirectory",
            target,
            "-NonInteractive",
            "-RepoListFile",
            selection,
            "-WorkflowConfigFile",
            saved,
            "-ContextLimitPercent",
            values["slider-context"],
        ]

    def prepare():
        return transaction.prepare(root, [repo], config, "", True, ROOT, command)

    for explicit in (True, False):
        if not explicit:
            config.pop("continuity-packet-bytes")
        plan = prepare()
        assert transaction_fixtures.files(root) == before
        receipt = transaction.apply(plan, plan["preview_id"])
        applied = json.loads(shield.read_text())
        assert applied["owner_setting"] == "preserve"
        assert applied["context_limit_percent"] == 0
        assert applied["evidence_selection_mode"] == "auto"
        if explicit:
            assert applied["continuity_packet_max_bytes"] == 4096
        else:
            assert "continuity_packet_max_bytes" not in applied
        transaction.reverse(
            root, receipt, transaction.reverse(root, receipt)["preview_id"]
        )
        assert transaction_fixtures.files(root) == before

    config["continuity-packet-bytes"] = 65537
    with pytest.raises(ValueError, match="continuity-packet-bytes"):
        prepare()
    assert transaction_fixtures.files(root) == before


@pytest.mark.parametrize("platform", ["linux", "windows"])
def test_invalid_context_choices_cannot_register_schedule(request, platform):
    fixture = request.getfixturevalue(platform)
    home = fixture.home if platform == "linux" else Path(fixture["user_root"])
    config = home / ".anisguard/config.json"
    config.parent.mkdir(exist_ok=True)
    for invalid in (
        {"evidence-selection-mode": "AUTO"},
        {"evidence-selection-mode": None},
        {"continuity-packet-bytes": None},
        {"continuity-packet-bytes": 1024.0},
        {"continuity-packet-bytes": True},
        {"continuity-packet-bytes": 65537},
    ):
        config.write_text(json.dumps(invalid))
        before = config.read_bytes()
        if platform == "linux":
            result = fixture.enable("--plan-file", fixture.review_file(), ok=False)
            assert not result["scheduler_applied"] and not fixture.mutations()
            state = scheduler_fixtures.linux_state(fixture)
            assert "owner-command # preserve" in state["cron"]
        else:
            result = scheduler_fixtures.windows_ps(
                fixture,
                "$code='accepted';try{$null=Invoke-AutoShieldReviewRequest "
                "@{action='preview';target=$w.root;repos=$w.repos;user_root="
                "$w.user_root;enable=$true} $transport $w.now}catch{"
                "$code=$_.Exception.Message}\n"
                "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
                "@{code=$code;calls=@($folder.Calls)}))",
            )
            assert result["code"] != "accepted" and result["calls"] == []
        assert config.read_bytes() == before
        assert not (home / ".anisguard/autoshield.log").exists()

    config.write_text(
        json.dumps(
            {
                "slider-context": "0",
                "evidence-selection-mode": "auto",
                "continuity-packet-bytes": "16384",
            }
        )
    )
    before = config.read_bytes()
    if platform == "linux":
        result = fixture.enable("--plan-file", fixture.review_file())
        assert result["success"] and not result["scheduler_applied"]
        assert not fixture.mutations()
    else:
        result = scheduler_fixtures.windows_ps(
            fixture,
            "$preview=Invoke-AutoShieldReviewRequest "
            "@{action='preview';target=$w.root;repos=$w.repos;user_root="
            "$w.user_root;enable=$true} $transport $w.now\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{preview=$preview;calls=@($folder.Calls)}))",
        )
        assert result["preview"]["success"]
        assert not result["preview"]["public"]["scheduler_applied"]
        assert not any(
            call.startswith(("register", "remove", "enabled:"))
            for call in result["calls"]
        )
    assert config.read_bytes() == before
