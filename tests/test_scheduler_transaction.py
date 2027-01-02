"""Real scheduler core with stateful inert transport; never invokes OS commands."""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from anisguard.platform import scheduler_transaction as scheduler

NOW = datetime(2026, 10, 6, 9, 0, tzinfo=timezone.utc)


class FakeTransport:
    def __init__(self, home):
        self.home = home
        self.calls = []
        self.cron = "MAILTO=owner\n15 * * * * owner-command # preserve\n"
        self.systemd = True
        self.cron_available = True
        self.enabled = False
        self.active = False
        self.service_active = "inactive"
        self.dropins = ""
        self.fragment = None
        self.failure = None
        self.hook = None
        self.cron_read_error = False
        self.service_fragment = None
        self.service_dropins = ""
        self.service_enablement = "static"
        self.empty_absent_states = False

    def available(self, name):
        return self.systemd if name == "systemctl" else self.cron_available

    def run(self, argv, input=None):
        self.calls.append((list(argv), input))
        if self.hook:
            self.hook(self, argv)

        def result(code=0, out="", err=""):
            return subprocess.CompletedProcess(argv, code, out, err)

        action = (
            argv[2]
            if argv[0] == "systemctl"
            else argv[1]
            if argv[0] == "crontab"
            else "job"
        )
        if self.failure == action:
            return result(9, "", "injected failure")
        if argv[0] == "systemctl":
            return self.systemctl(argv, action, result)
        if argv[0] == "crontab":
            return self.crontab(action, input, result)
        return result(out="inert job reported\n")

    def systemctl(self, argv, action, result):
        if action == "show-environment":
            return result(0 if self.systemd else 1)
        if action == "show":
            name = argv[3]
            present = (self.home / ".config/systemd/user" / name).exists()
            values = {
                "LoadState": "loaded" if present else "not-found",
                "FragmentPath": (
                    (
                        self.fragment
                        if name == scheduler.TIMER
                        else self.service_fragment
                    )
                    or str(self.home / ".config/systemd/user" / name)
                )
                if present
                else "",
                "DropInPaths": self.dropins
                if name == scheduler.TIMER
                else self.service_dropins,
                "UnitFileState": (
                    "enabled"
                    if self.enabled
                    else "disabled"
                    if present
                    else "not-found"
                )
                if name == scheduler.TIMER
                else self.service_enablement
                if present
                else "not-found",
                "ActiveState": ("active" if self.active else "inactive")
                if name == scheduler.TIMER
                else self.service_active,
            }
            if not present and self.empty_absent_states:
                values["UnitFileState"] = ""
            properties = argv[-1].split("=", 1)[1].split(",")
            return result(
                out="".join(key + "=" + values[key] + "\n" for key in properties)
            )
        link = self.home / ".config/systemd/user/timers.target.wants" / scheduler.TIMER
        if action == "enable":
            self.enabled = True
            link.parent.mkdir(parents=True, exist_ok=True)
            if not link.is_symlink():
                link.symlink_to(self.home / ".config/systemd/user" / scheduler.TIMER)
        if action == "disable":
            self.enabled = False
            link.unlink(missing_ok=True)
        if action == "start":
            self.active = True
        if action == "stop":
            self.active = False
        return result()

    def crontab(self, action, input, result):
        if action == "-l":
            if self.cron_read_error:
                return result(2, "", "permission denied")
            return (
                result(out=self.cron)
                if self.cron is not None
                else result(1, "", "no crontab for test\n")
            )
        if action == "-":
            self.cron = input
        if action == "-r":
            self.cron = None
        return result()


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "projects"
    root.mkdir()
    repo = root / "selected"
    repo.mkdir()
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    from anisguard.paths import resolve_runtime_script

    for name in scheduler.SOURCE_NAMES:
        source = resolve_runtime_script(scheduler.ROOT, name)
        if source.is_file() and name != "gem-core":
            target = runtime / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    for source in scheduler.ROOT.glob("*_contract.json"):
        shutil.copy2(source, runtime / source.name)
    transport = FakeTransport(home)
    return root, repo, runtime, home, transport


def plan(workspace, **fields):
    root, repo, runtime, home, transport = workspace
    return scheduler.prepare(
        root,
        [repo],
        fields.pop("config", {}),
        runtime,
        home,
        enable=fields.pop("enable", True),
        transport=transport,
        now=fields.pop("now", NOW),
        **fields,
    )


def apply(workspace, value=None, **fields):
    value = value or plan(workspace)
    return scheduler.apply(
        value,
        value["preview_id"],
        transport=workspace[-1],
        now=fields.pop("now", NOW),
        **fields,
    )


def owner(workspace):
    return Path(workspace[3]) / scheduler.BASE / "ownership.json"


def receipt(value):
    return json.loads((Path(value["receipt_dir"]) / "receipt.json").read_bytes())


def reverse(workspace, result):
    root, _, _, home, transport = workspace
    preview = scheduler.reverse(
        root, result["receipt_dir"], user_root=home, transport=transport
    )
    return scheduler.reverse(
        root, result["receipt_dir"], preview["preview_id"], home, transport=transport
    )


def test_preview_read_only_stable_id_and_distinct_librarian_scope(workspace):
    root, repo, runtime, home, transport = workspace
    first = plan(workspace)
    second = plan(workspace, now=NOW + timedelta(seconds=2))
    assert first["preview_id"] == second["preview_id"]
    assert first["manifest"]["run_id"] == second["manifest"]["run_id"]
    public = scheduler.public_preview(first)
    assert public["jobs"][0]["scope"] == str(root)
    assert public["jobs"][1]["scope"] == str(runtime)
    assert str(repo) != public["jobs"][1]["scope"]
    maintenance = public["maintenance"]
    assert maintenance["planned"] and not maintenance["registered"]
    assert maintenance["repo_scope"] == str(runtime)
    assert maintenance["schedule"]["mechanism"] == "cron"
    assert maintenance["schedule"]["expression"] == "0 * * * *"
    assert maintenance["schedule"]["last_run"] is None
    assert maintenance["schedule"]["next_run"] is None
    assert maintenance["candidate_changes"] is None and maintenance["failures"] is None
    assert "owner-command" not in json.dumps(public)
    assert not (home / ".anisguard").exists()
    assert all(
        argv[0] == "crontab"
        and argv[1] == "-l"
        or argv[0] == "systemctl"
        and argv[2] in ("show", "show-environment")
        for argv, _ in transport.calls
    )


def test_maintenance_inspection_distinguishes_absence_from_registered_report(workspace):
    _, _, _, home, transport = workspace
    absent = scheduler.inspect(home, transport=transport)["maintenance"]
    assert not absent["registered"] and not absent["planned"]
    assert absent["schedule"]["expression"] is None
    applied = apply(workspace)
    transport.calls.clear()
    current = scheduler.inspect(home, transport=transport)["maintenance"]
    assert current["registered"] and not current["planned"]
    assert current["schedule"]["last_run"] is None
    assert current["schedule"]["next_run"] is None
    assert current["candidate_changes"] is None and current["failures"] is None
    assert all(
        argv[0] == "crontab"
        and argv[1] == "-l"
        or argv[0] == "systemctl"
        and argv[2] in ("show", "show-environment")
        for argv, _ in transport.calls
    )
    assert Path(applied["receipt_dir"]).is_dir()


def test_preview_without_cron_never_implies_a_planned_maintenance_job(workspace):
    workspace[-1].cron_available = False
    preview = scheduler.public_preview(plan(workspace))
    assert not preview["maintenance"]["planned"]
    assert preview["maintenance"]["schedule"]["expression"] is None
    assert all(job["job_id"] != "librarian" for job in preview["jobs"])


def test_reviewed_librarian_runner_executes_bounded_json_without_memory_changes(
    workspace,
):
    _, _, runtime, home, transport = workspace
    memory = runtime / ".agents/memory"
    memory.mkdir(parents=True)
    for tier in ("core", "episodic", "archival"):
        (memory / f"{tier}_memory.md").write_text(f"# {tier}\n")
    before = {path.name: path.read_bytes() for path in memory.iterdir()}
    applied = apply(workspace)
    receipt = json.loads((Path(applied["receipt_dir"]) / "receipt.json").read_bytes())
    manifest = home / scheduler.BASE / "runs" / receipt["run_id"] / "manifest.json"
    # Only the copied one-shot reporter runs; all scheduler commands stay fake.
    transport.run_job = lambda argv, fd: scheduler._bounded_process(
        argv, log_fd=fd, timeout=15
    )
    outcome = scheduler.run_manifest(manifest, "librarian", transport=transport)
    lines = Path(outcome["log_path"]).read_text().splitlines()
    report = next(json.loads(line) for line in lines if line.startswith("{"))
    assert report["kind"] == "repository_memory_maintenance_report"
    assert report["changes_applied"] == 0 and report["health"] == "complete"
    assert {path.name: path.read_bytes() for path in memory.iterdir()} == before
    assert outcome["semantic_outcome_verified"] is False


def test_systemd_apply_then_exact_reverse_preserves_prior_cron(workspace):
    prior = workspace[-1].cron
    result = apply(workspace)
    assert receipt(result)["state"] == "applied"
    assert workspace[-1].enabled and workspace[-1].active
    assert workspace[-1].cron.count("# anisguard-librarian") == 1
    assert "# anisguard-autoshield" not in workspace[-1].cron
    assert workspace[-1].cron.startswith(prior)
    assert owner(workspace).exists()
    assert reverse(workspace, result)["reversed"] is True
    assert workspace[-1].cron == prior
    assert not workspace[-1].enabled and not workspace[-1].active
    assert not owner(workspace).exists()
    directory = Path(result["receipt_dir"])
    assert (directory / "displaced.json").exists()
    assert (directory / "before.json").exists()
    assert (
        Path(workspace[3])
        / scheduler.BASE
        / "runs"
        / result["run_id"]
        / "manifest.json"
    ).exists()


def test_cron_apply_reverse_and_original_absence_are_distinct(workspace):
    workspace[-1].systemd = False
    workspace[-1].cron = None
    result = apply(workspace, plan(workspace, mechanism="cron"))
    assert workspace[-1].cron.count("# anisguard-autoshield") == 1
    assert workspace[-1].cron.count("# anisguard-librarian") == 1
    reverse(workspace, result)
    assert workspace[-1].cron is None


@pytest.mark.parametrize(
    "collision", ["unit", "cron-tag", "storage", "symlink", "mask", "dropin", "running"]
)
def test_unknown_or_unsupported_scheduler_state_refuses_before_mutation(
    workspace, collision
):
    _, _, _, home, transport = workspace
    if collision == "unit":
        target = home / ".config/systemd/user" / scheduler.TIMER
        target.parent.mkdir(parents=True)
        target.write_text("foreign unit")
    elif collision == "cron-tag":
        transport.cron += "0 * * * * owner-job # anisguard-autoshield\n"
    elif collision == "storage":
        target = home / scheduler.BASE
        target.mkdir(parents=True)
        (target / "unknown").write_text("owner")
    elif collision == "symlink":
        target = home / ".config/systemd/user"
        target.parent.mkdir(parents=True)
        target.symlink_to(home, target_is_directory=True)
    elif collision == "mask":
        target = home / ".config/systemd/user" / scheduler.TIMER
        target.parent.mkdir(parents=True)
        target.symlink_to("/dev/null")
    elif collision == "dropin":
        transport.dropins = "/foreign/override.conf"
    else:
        transport.service_active = "active"
    prior = transport.cron
    with pytest.raises(scheduler.SchedulerError):
        value = plan(workspace)
        scheduler.apply(value, value["preview_id"], transport=transport, now=NOW)
    assert transport.cron == prior
    assert not owner(workspace).exists()


@pytest.mark.parametrize(
    "change", ["source", "cron", "config", "foreign-root", "time", "ack", "tamper"]
)
def test_expiry_scope_source_config_and_state_drift_refuse(workspace, change):
    value = plan(workspace)
    extra = {}
    if change == "source":
        (workspace[2] / "Deploy-Shield.sh").write_text("changed source")
    elif change == "cron":
        workspace[-1].cron += "owner late edit\n"
    elif change == "config":
        value["config"]["slider-context"] = 9
    elif change == "foreign-root":
        value["root"] = str(workspace[3])
    elif change == "time":
        extra["now"] = NOW + timedelta(seconds=scheduler.MAX_PREVIEW_SECONDS)
    elif change == "tamper":
        value["desired"]["cron"]["text"] = "foreign replacement\n"
    expected = "wrong" if change == "ack" else value["preview_id"]
    prior = workspace[-1].cron
    with pytest.raises(scheduler.SchedulerError):
        scheduler.apply(
            value, expected, transport=workspace[-1], now=extra.get("now", NOW)
        )
    assert workspace[-1].cron == prior
    assert not owner(workspace).exists()


@pytest.mark.parametrize("failure", ["daemon-reload", "-", "enable", "start"])
def test_partial_os_failures_keep_preimages_and_actual_post_state(workspace, failure):
    prior = workspace[-1].cron
    value = plan(workspace)
    workspace[-1].failure = failure
    with pytest.raises(scheduler.SchedulerError, match="recovery receipt"):
        apply(workspace, value)
    directories = list((workspace[3] / scheduler.BASE / "receipts").iterdir())
    assert len(directories) == 1
    data = json.loads((directories[0] / "receipt.json").read_bytes())
    assert data["state"] == "failed"
    assert data["steps"][-1]["state"] == "failed"
    assert (
        data["payload_hashes"]["before.json"] and data["payload_hashes"]["after.json"]
    )
    workspace[-1].failure = None
    reverse(workspace, {"receipt_dir": str(directories[0])})
    assert workspace[-1].cron == prior
    assert not owner(workspace).exists()


def test_runner_frozen_preferences_and_literal_arguments(workspace):
    config = {
        "slider-context": 0,
        "cb-aiexclude": False,
        "cb-copilotignore": False,
        "cb-claudemd": False,
        "cb-repomemory": False,
        "cb-globalmemory": False,
        "workflow": {"depth": 70, "overrides": {}},
        "evidence-selection-mode": "auto",
        "continuity-packet-bytes": 8192,
    }
    result = apply(workspace, plan(workspace, config=config))
    manifest = (
        workspace[3] / scheduler.BASE / "runs" / result["run_id"] / "manifest.json"
    )
    (workspace[3] / ".anisguard/config.json").write_text(
        json.dumps({"slider-context": 100, "cb-aiexclude": True})
    )
    value = scheduler.run_manifest(manifest, "autosweep", transport=workspace[-1])
    command = workspace[-1].calls[-1][0]
    assert command[command.index("-l") + 1] == "0"
    assert not set(command) & {"-a", "-c", "-d", "-m", "-g"}
    frozen = json.loads((manifest.parent / "workflow.json").read_bytes())
    assert (
        frozen["workflow"]["depth"] == 70 and frozen["continuity-packet-bytes"] == 8192
    )
    assert value["settings_source"] == "reviewed_manifest"
    scheduler.run_manifest(manifest, "librarian", transport=workspace[-1])
    assert workspace[-1].calls[-1][0][-1] == str(workspace[2])
    assert "--json" in workspace[-1].calls[-1][0]


@pytest.mark.parametrize("drift", ["source", "manifest", "workflow", "inactive"])
def test_runner_fails_closed_on_frozen_payload_source_or_admission_drift(
    workspace, drift
):
    result = apply(workspace)
    manifest = (
        workspace[3] / scheduler.BASE / "runs" / result["run_id"] / "manifest.json"
    )
    if drift == "source":
        (workspace[2] / "Deploy-Shield.sh").write_text("later source")
    elif drift == "manifest":
        manifest.write_bytes(
            manifest.read_bytes().replace(b"only_new_deploy", b"foreign_exec")
        )
    elif drift == "workflow":
        (manifest.parent / "workflow.json").write_text("{}")
    else:
        value = json.loads(owner(workspace).read_bytes())
        value["enabled"] = False
        value["payload_hash"] = scheduler._digest(
            {k: v for k, v in value.items() if k != "payload_hash"}
        )
        owner(workspace).write_bytes(scheduler._owned(value, scheduler.OWNER))
    count = len(workspace[-1].calls)
    with pytest.raises(scheduler.SchedulerError):
        scheduler.run_manifest(manifest, "autosweep", transport=workspace[-1])
    assert len(workspace[-1].calls) == count


def test_update_disable_and_restore_owned_schedule(workspace):
    initial = apply(workspace)
    prior = scheduler.inspect(workspace[3], transport=workspace[-1])
    disabled = apply(workspace, plan(workspace, enable=False))
    assert scheduler.inspect(workspace[3], transport=workspace[-1])["enabled"] is False
    reverse(workspace, disabled)
    restored = scheduler.inspect(workspace[3], transport=workspace[-1])
    assert restored["state_hash"] == prior["state_hash"]
    reverse(workspace, initial)


def test_reverse_refuses_foreign_drift_and_corrupt_payload(workspace):
    result = apply(workspace)
    workspace[-1].cron += "owner late edit\n"
    with pytest.raises(scheduler.SchedulerError, match="drift"):
        reverse(workspace, result)
    assert workspace[-1].cron.endswith("owner late edit\n")
    workspace[-1].cron = workspace[-1].cron.removesuffix("owner late edit\n")
    (Path(result["receipt_dir"]) / "before.json").write_text("{}")
    with pytest.raises(scheduler.SchedulerError, match="payload"):
        reverse(workspace, result)


def test_busy_lock_and_immutable_run_collision_preserve_unknown_bytes(workspace):
    value = plan(workspace)
    base = workspace[3] / scheduler.BASE
    base.mkdir(parents=True)
    (base / "lock").write_text("unknown owner lock")
    with pytest.raises(scheduler.SchedulerError, match="lock"):
        apply(workspace, value)
    assert (base / "lock").read_text() == "unknown owner lock"
    (base / "lock").unlink()
    directory = base / "runs" / value["manifest"]["run_id"]
    directory.mkdir(parents=True)
    (directory / "manifest.json").write_text("unknown bytes")
    with pytest.raises(scheduler.SchedulerError, match="incomplete") as failure:
        apply(workspace, value)
    assert failure.value.receipt_dir == value["receipt_dir"]
    assert failure.value.state == "failed"
    assert (directory / "manifest.json").read_text() == "unknown bytes"


def test_literal_unit_rendering_escapes_shell_and_systemd_expansion(workspace):
    value = plan(workspace)
    assert (
        scheduler._unit_argument('/root/$(echo bad)/100%/"quote"')
        == '"/root/$$(echo bad)/100%%/\\"quote\\""'
    )
    command = scheduler._runner_argv(
        Path("/literal/$(touch bad)/manifest.json"), value["manifest"], "autosweep"
    )
    assert command[-3] == "/literal/$(touch bad)/manifest.json"
    assert "-c" not in command


@pytest.mark.parametrize(
    "config",
    [
        {"cb-repomemory": "yes"},
        {"slider-context": True},
        {"workflow": []},
        {"evidence-selection-mode": "other"},
        {"continuity-packet-bytes": 0},
    ],
)
def test_invalid_consumed_preferences_refuse_before_registration(workspace, config):
    with pytest.raises(scheduler.SchedulerError):
        plan(workspace, config=config)
    assert not owner(workspace).exists()


def test_unrelated_saved_keys_are_excluded_and_missing_cap_preserved(workspace):
    value = plan(workspace, config={"owner-unrelated": "private unrelated text"})
    assert "owner-unrelated" not in value["config"]
    assert "continuity-packet-bytes" not in value["config"]
    assert "evidence-selection-mode" not in value["config"]


def test_review_lifetime_and_authoritative_choices_preflight_read_only(workspace):
    value = plan(workspace, config={"slider-context": 50})
    assert scheduler._time(value["valid_until"]) - scheduler._time(
        value["created_at"]
    ) == timedelta(seconds=600)
    ready = scheduler.preflight(
        value,
        value["preview_id"],
        transport=workspace[-1],
        now=NOW + timedelta(seconds=599),
        current_config={"slider-context": 50},
    )
    assert ready["receipt_dir"] == value["receipt_dir"]
    with pytest.raises(scheduler.SchedulerError, match="choices changed"):
        scheduler.preflight(
            value,
            value["preview_id"],
            transport=workspace[-1],
            now=NOW,
            current_config={"slider-context": 51},
        )
    with pytest.raises(scheduler.SchedulerError, match="expired"):
        scheduler.preflight(
            value,
            value["preview_id"],
            transport=workspace[-1],
            now=NOW + timedelta(seconds=600),
        )
    assert not (workspace[3] / ".anisguard").exists()


@pytest.mark.parametrize("foreign", ["fragment", "dropin", "enablement"])
def test_inactive_foreign_service_and_custom_enablement_are_preserved(
    workspace, foreign
):
    apply(workspace)
    transport = workspace[-1]
    if foreign == "fragment":
        transport.service_fragment = "/foreign/service"
    if foreign == "dropin":
        transport.service_dropins = "/foreign/dropin"
    if foreign == "enablement":
        transport.service_enablement = "enabled"
    before = transport.cron
    with pytest.raises(scheduler.SchedulerError, match="unsupported"):
        plan(workspace)
    assert transport.cron == before


def test_default_off_is_a_read_only_no_change(workspace):
    value = plan(workspace, enable=False)
    transport = workspace[-1]
    transport.calls.clear()
    result = apply(workspace, value)
    assert (
        result["no_change"]
        and result["receipt_dir"] is None
        and not result["scheduler_applied"]
    )
    assert not (workspace[3] / ".anisguard").exists()
    assert all(
        argv[0] == "crontab"
        and argv[1] == "-l"
        or argv[0] == "systemctl"
        and argv[2] == "show"
        for argv, _ in transport.calls
    )
    assert not scheduler.inspect(workspace[3], transport=transport)["registered"]


def test_disabled_bookkeeping_is_not_registered_and_noop_does_not_reload(workspace):
    apply(workspace)
    disabled = apply(workspace, plan(workspace, enable=False))
    inspection = scheduler.inspect(workspace[3], transport=workspace[-1])
    assert inspection["bookkeeping_present"] and not inspection["registered"]
    workspace[-1].calls.clear()
    value = apply(workspace, plan(workspace, enable=False))
    assert not any(
        argv[0] == "crontab"
        and argv[1] != "-l"
        or argv[0] == "systemctl"
        and argv[2] == "daemon-reload"
        for argv, _ in workspace[-1].calls
    )
    reverse(workspace, value)
    assert receipt(disabled)["state"] == "applied"


def test_reverse_failure_journal_retry_preserves_displaced_and_prior_snapshot(
    workspace,
):
    result = apply(workspace)
    directory = Path(result["receipt_dir"])
    post = (directory / "after.json").read_bytes()
    preview = scheduler.reverse(
        workspace[0], directory, user_root=workspace[3], transport=workspace[-1]
    )
    assert "owner-command" not in json.dumps(preview)
    assert preview["restoration"]["targets"][0]["sha256"] is None
    workspace[-1].failure = "daemon-reload"
    with pytest.raises(scheduler.SchedulerError) as failure:
        scheduler.reverse(
            workspace[0],
            directory,
            preview["preview_id"],
            workspace[3],
            transport=workspace[-1],
        )
    assert failure.value.state == "reverse_failed" and failure.value.receipt_dir == str(
        directory
    )
    displaced = (directory / "displaced.json").read_bytes()
    assert receipt(result)["steps"][-1]["state"] == "failed"
    workspace[-1].failure = None
    reverse(workspace, result)
    assert (directory / "displaced.json").read_bytes() == displaced
    assert (directory / "after.json").read_bytes() == post


def test_reverse_retry_rejects_foreign_change_after_failure(workspace):
    result = apply(workspace)
    workspace[-1].failure = "daemon-reload"
    with pytest.raises(scheduler.SchedulerError):
        reverse(workspace, result)
    workspace[-1].failure = None
    workspace[-1].cron += "external edit\n"
    with pytest.raises(scheduler.SchedulerError, match="drift"):
        reverse(workspace, result)
    assert workspace[-1].cron.endswith("external edit\n")


def test_apply_detects_external_interstep_drift_and_does_not_restore_foreign_edit(
    workspace,
):
    value = plan(workspace)
    transport = workspace[-1]
    changed = False

    def hook(state, argv):
        nonlocal changed
        if argv[0] == "systemctl" and argv[2] == "daemon-reload" and not changed:
            state.cron += "external writer edit\n"
            changed = True

    transport.hook = hook
    with pytest.raises(scheduler.SchedulerError) as failed:
        apply(workspace, value)
    assert failed.value.receipt_dir == value["receipt_dir"]
    assert receipt({"receipt_dir": value["receipt_dir"]})["error"] == "SchedulerDrift"
    transport.hook = None
    with pytest.raises(scheduler.SchedulerError, match="External scheduler drift"):
        reverse(workspace, {"receipt_dir": value["receipt_dir"]})
    assert transport.cron.endswith("external writer edit\n")


def test_source_change_during_apply_keeps_admission_suspended(workspace):
    value = plan(workspace)
    transport = workspace[-1]

    def hook(state, argv):
        if argv[0] == "systemctl" and argv[2] == "enable":
            (workspace[2] / "Deploy-Shield.sh").write_text("changed during transaction")

    transport.hook = hook
    with pytest.raises(scheduler.SchedulerError):
        apply(workspace, value)
    assert json.loads(owner(workspace).read_bytes())["enabled"] is False
    assert not transport.active


@pytest.mark.parametrize(
    "malice", ["unit-escape", "link-escape", "owner-root", "extra-field"]
)
def test_recomputed_recovery_payload_cannot_expand_restore_scope(workspace, malice):
    result = apply(workspace)
    directory = Path(result["receipt_dir"])
    data = receipt(result)
    snapshot = json.loads((directory / "before.json").read_bytes())
    if malice == "unit-escape":
        snapshot["units"]["../../../foreign"] = snapshot["units"].pop(scheduler.SERVICE)
    if malice == "link-escape":
        snapshot["links"][str(workspace[3] / "foreign")] = "foreign"
    if malice == "owner-root":
        snapshot["user_root"] = str(workspace[0])
    if malice == "extra-field":
        snapshot["unknown"] = "unsupported"
    raw = scheduler._owned(snapshot, scheduler.SNAPSHOT_OWNER)
    (directory / "before.json").write_bytes(raw)
    data["before_hash"] = scheduler._digest(snapshot)
    data["payload_hashes"]["before.json"] = scheduler._hash(raw)
    (directory / "receipt.json").write_bytes(
        scheduler._owned(data, scheduler.RECEIPT_OWNER)
    )
    with pytest.raises(scheduler.SchedulerError):
        reverse(workspace, result)
    assert not (workspace[3] / "foreign").exists()


def cronie_command(command):
    # Equivalent percent pass in cronie src/do_command.c lines 163-187.
    output = []
    escaped = False
    for char in command:
        if escaped:
            if char == "%":
                output.pop()
            output.append(char)
            escaped = False
            continue
        if char == "\\":
            escaped = True
            output.append(char)
            continue
        if char == "%":
            return "".join(output), True
        output.append(char)
    return "".join(output), False


@pytest.mark.parametrize(
    "argument",
    [
        "/legal/100%/literal",
        "/literal/\\%/x",
        "/literal/'quote'%/$(touch bad)",
        "%",
        "%tail",
        "before%",
        "before%%after",
    ],
)
def test_percent_cron_parser_retains_exact_literal_argv(argument):
    argv = [
        "/usr/bin/python3",
        "/runtime/scheduler_transaction.py",
        "run",
        "--manifest",
        argument,
        "--job",
        "autosweep",
    ]
    rendered = scheduler._cron_command(argv)
    parsed, stdin_split = cronie_command(rendered)
    assert not stdin_split
    import shlex

    assert shlex.split(parsed) == argv


def test_runner_logs_are_fixed_append_only_and_preserve_diagnostics(workspace):
    result = apply(workspace)
    manifest = (
        workspace[3] / scheduler.BASE / "runs" / result["run_id"] / "manifest.json"
    )
    log = workspace[3] / ".anisguard/autoshield.log"
    log.write_bytes(b"owner prior diagnostics\n")
    run = scheduler.run_manifest(manifest, "autosweep", transport=workspace[-1])
    assert run["log_path"] == str(log)
    assert log.read_bytes().startswith(b"owner prior diagnostics\n")
    assert b"inert job reported" in log.read_bytes()
    assert log.read_bytes().endswith(b"[exit 0]\n")


@pytest.mark.parametrize("unsafe", ["symlink", "full", "hardlink"])
def test_runner_refuses_unsafe_or_full_logs_without_deletion(workspace, unsafe):
    result = apply(workspace)
    manifest = (
        workspace[3] / scheduler.BASE / "runs" / result["run_id"] / "manifest.json"
    )
    log = workspace[3] / ".anisguard/autoshield.log"
    foreign = workspace[3] / "foreign"
    foreign.write_bytes(b"preserve")
    if unsafe == "symlink":
        log.symlink_to(foreign)
    elif unsafe == "hardlink":
        os.link(foreign, log)
    else:
        with log.open("wb") as stream:
            stream.truncate(scheduler.MAX_LOG_BYTES)
    count = len(workspace[-1].calls)
    with pytest.raises(scheduler.SchedulerError):
        scheduler.run_manifest(manifest, "autosweep", transport=workspace[-1])
    assert len(workspace[-1].calls) == count and foreign.read_bytes() == b"preserve"
    assert log.exists()


@pytest.mark.parametrize("mutation", ["executable", "extra", "duplicate-job"])
def test_rehashed_manifest_does_not_authorize_arbitrary_executable_or_extra_fields(
    workspace, mutation
):
    value = plan(workspace)
    manifest = value["manifest"]
    if mutation == "executable":
        manifest["bash_executable"] = "/foreign/executable"
    if mutation == "extra":
        manifest["log_path"] = "/foreign/log"
    if mutation == "duplicate-job":
        manifest["jobs"].append(copy.deepcopy(manifest["jobs"][0]))
    manifest["run_id"] = scheduler._digest(
        {k: v for k, v in manifest.items() if k != "run_id"}
    )[:32]
    value["preview_id"] = scheduler._preview_identity(value)
    with pytest.raises(scheduler.SchedulerError):
        scheduler.public_preview(value)


class FakeBridge:
    def __init__(self, response=None, code=0):
        self.response = response or {"success": True}
        self.code = code
        self.calls = []

    def run(self, argv, input=None):
        self.calls.append((list(argv), input))
        return subprocess.CompletedProcess(
            argv, self.code, json.dumps(self.response), ""
        )


@pytest.mark.parametrize(
    "action",
    ["prepare", "preflight", "apply", "reverse", "inspect", "run", "public-preview"],
)
def test_windows_bridge_uses_fixed_argv_and_structured_private_stdin(
    workspace, monkeypatch, action
):
    monkeypatch.setattr(scheduler, "_is_windows", lambda: True)
    monkeypatch.setattr(scheduler, "_windows_host", lambda: "/fixed/powershell.exe")
    bridge = FakeBridge({"success": True, "plan": {"platform": "windows"}})
    private = {
        "platform": "windows",
        "private_prior_acl": "SECRET_LITERAL_$(touch /bad)",
    }
    if action == "prepare":
        scheduler.prepare(
            workspace[0],
            [workspace[1]],
            {},
            workspace[2],
            workspace[3],
            enable=True,
            transport=bridge,
            now=NOW,
        )
    if action == "preflight":
        scheduler.preflight(
            private,
            "id",
            transport=bridge,
            current_config={"slider-context": 50},
            now=NOW,
        )
    if action == "apply":
        scheduler.apply(private, "id", transport=bridge, current_config={}, now=NOW)
    if action == "reverse":
        scheduler.reverse(
            workspace[0], workspace[3] / "receipt", "id", workspace[3], transport=bridge
        )
    if action == "inspect":
        scheduler.inspect(workspace[3], transport=bridge)
    if action == "run":
        scheduler.run_manifest(workspace[3] / "manifest", "autosweep", transport=bridge)
    if action == "public-preview":
        scheduler.public_preview(private, transport=bridge)
    argv, raw = bridge.calls[0]
    request = json.loads(raw)
    assert argv == [
        "/fixed/powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(scheduler.ROOT / "scripts/scheduler_transaction.ps1"),
        "-JsonStdin",
    ]
    assert "SECRET_LITERAL" not in " ".join(argv)
    assert request["action"] == {"prepare": "preview", "run": "run"}.get(action, action)
    if action in ("apply", "preflight", "public-preview"):
        assert request["plan"] == private
    assert not (workspace[3] / ".anisguard").exists()


def test_windows_bridge_structured_failure_retains_exact_scoped_receipt(
    workspace, monkeypatch
):
    monkeypatch.setattr(scheduler, "_is_windows", lambda: True)
    monkeypatch.setattr(scheduler, "_windows_host", lambda: "/fixed/powershell.exe")
    directory = str(workspace[3] / scheduler.BASE / "receipts" / ("a" * 32))
    bridge = FakeBridge(
        {
            "success": False,
            "state": "failed",
            "error": "apply_failed",
            "receipt_dir": directory,
            "recovery_requires_inspection": True,
            "real_os_acceptance": False,
        }
    )
    with pytest.raises(scheduler.SchedulerError) as failure:
        scheduler.apply({"user_root": str(workspace[3])}, "id", transport=bridge)
    assert failure.value.receipt_dir == directory and failure.value.state == "failed"
    assert failure.value.outcome["recovery_requires_inspection"] is True
    assert failure.value.outcome["real_os_acceptance"] is False
    bridge.response["recovery_requires_inspection"] = "true"
    with pytest.raises(scheduler.SchedulerError, match="failure metadata") as malformed:
        scheduler.apply({"user_root": str(workspace[3])}, "id", transport=bridge)
    assert malformed.value.receipt_dir == directory
    assert malformed.value.outcome["recovery_requires_inspection"] is True
    bridge.response["recovery_requires_inspection"] = True
    bridge.response["receipt_dir"] = str(workspace[0] / "foreign")
    with pytest.raises(scheduler.SchedulerError, match="Foreign"):
        scheduler.apply({"user_root": str(workspace[3])}, "id", transport=bridge)


def test_real_absent_systemd_empty_unit_state_is_normalized_read_only(workspace):
    transport = workspace[-1]
    transport.empty_absent_states = True
    value = plan(workspace, enable=False)
    assert value["before"]["systemd"]["unit_file_state"] == "not-found"
    assert value["before"]["systemd"]["service_unit_file_state"] == "not-found"
    assert apply(workspace, value)["no_change"]
    assert not (workspace[3] / ".anisguard").exists()


class PipeProcess:
    def __init__(self, argv, options, out=b"", err=b"", code=0, timeout=False):
        import tempfile

        self.pid = 192837
        self.code = code
        self.timeout = timeout
        self.waits = 0
        self.options = options
        self.killed = False
        self.stdout = tempfile.TemporaryFile()
        self.stdout.write(out)
        self.stdout.seek(0)
        self.stderr = (
            None if options["stderr"] == subprocess.STDOUT else tempfile.TemporaryFile()
        )
        if self.stderr is not None:
            self.stderr.write(err)
            self.stderr.seek(0)
        self.stdin = (
            tempfile.TemporaryFile() if options["stdin"] == subprocess.PIPE else None
        )

    def wait(self, timeout=None):
        self.waits += 1
        if self.timeout and self.waits == 1:
            raise subprocess.TimeoutExpired("fixed-fixture", timeout)
        return self.code

    def kill(self):
        self.killed = True

    def poll(self):
        return self.code


@pytest.mark.parametrize(
    "mode", ["success", "output-bound", "timeout", "bad-utf8", "nonzero"]
)
def test_builtin_transport_finite_pipes_without_executing_os_commands(
    monkeypatch, mode
):
    calls = []
    stops = []

    def popen(argv, **options):
        calls.append((argv, options))
        output = (
            b"x" * (scheduler.MAX_BYTES + 1)
            if mode == "output-bound"
            else b"\xff"
            if mode == "bad-utf8"
            else b"valid Unicode " + "🌱".encode()
        )
        return PipeProcess(
            argv,
            options,
            out=output,
            err=b"fixture diagnostics",
            code=4 if mode == "nonzero" else 0,
            timeout=mode == "timeout",
        )

    monkeypatch.setattr(scheduler.subprocess, "Popen", popen)
    monkeypatch.setattr(
        scheduler.os, "killpg", lambda pid, sig: stops.append((pid, sig))
    )
    if mode in ("output-bound", "timeout", "bad-utf8"):
        with pytest.raises(scheduler.SchedulerError):
            scheduler._bounded_process(["/fixed/fixture"], input="private Ω", timeout=1)
    else:
        result = scheduler._bounded_process(
            ["/fixed/fixture"], input="private Ω", timeout=1
        )
        assert (
            result.stdout == "valid Unicode 🌱"
            and result.stderr == "fixture diagnostics"
        )
        assert result.returncode == (4 if mode == "nonzero" else 0)
    argv, options = calls[0]
    assert options["shell"] is False and argv == ["/fixed/fixture"]
    if mode in ("output-bound", "timeout"):
        assert stops


def test_builtin_job_transport_streams_to_fixed_diagnostics(monkeypatch, tmp_path):
    def popen(argv, **options):
        return PipeProcess(argv, options, out=b"chunk-one\nchunk-two\n")

    monkeypatch.setattr(scheduler.subprocess, "Popen", popen)
    log = tmp_path / "job.log"
    fd = os.open(log, os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
    try:
        result = scheduler.LinuxTransport().run_job(["/fixed/fixture"], fd)
        assert result.returncode == 0 and result.stdout == ""
    finally:
        os.close(fd)
    assert log.read_bytes() == b"chunk-one\nchunk-two\n"


@pytest.mark.parametrize(
    "raw",
    [
        '{"success":true,"success":false}',
        '{"success":NaN}',
        "[]",
        "not json",
        "[" * 1200 + "]" * 1200,
    ],
)
def test_windows_bridge_refuses_malformed_or_unbounded_protocol(
    workspace, monkeypatch, raw
):
    monkeypatch.setattr(scheduler, "_is_windows", lambda: True)
    monkeypatch.setattr(scheduler, "_windows_host", lambda: "/fixed/powershell.exe")
    bridge = FakeBridge()
    bridge.run = lambda argv, input=None: subprocess.CompletedProcess(argv, 0, raw, "")
    with pytest.raises(scheduler.SchedulerError):
        scheduler.inspect(workspace[3], transport=bridge)


def test_windows_bridge_unavailable_is_explicit_and_never_falls_back(
    monkeypatch, workspace
):
    monkeypatch.setattr(scheduler, "_is_windows", lambda: True)

    def absent():
        raise scheduler.SchedulerError("Windows PowerShell host unavailable")

    monkeypatch.setattr(scheduler, "_windows_host", absent)
    bridge = FakeBridge()
    with pytest.raises(scheduler.SchedulerError, match="unavailable"):
        scheduler.inspect(workspace[3], transport=bridge)
    assert bridge.calls == [] and not (workspace[3] / ".anisguard").exists()


def test_pending_receipt_without_os_change_has_reviewed_exact_recovery(workspace):
    value = plan(workspace)
    directory = workspace[3] / scheduler.BASE / "receipts" / value["receipt_id"]

    # Interrupt after preimages are persisted but before staging or OS changes.
    class Interrupted(BaseException):
        pass

    original = scheduler._ensure_run

    def interrupt(*args):
        raise Interrupted()

    scheduler._ensure_run = interrupt
    try:
        with pytest.raises(Interrupted):
            apply(workspace, value)
    finally:
        scheduler._ensure_run = original
    assert receipt({"receipt_dir": str(directory)})["state"] == "pending"
    reverse(workspace, {"receipt_dir": str(directory)})
    assert receipt({"receipt_dir": str(directory)})["state"] == "reversed"


def test_unknown_pending_os_change_is_refused_without_guessing_post_state(
    workspace, monkeypatch
):
    value = plan(workspace)

    class Interrupted(BaseException):
        pass

    def interrupt(home, manifest):
        workspace[-1].cron += "unknown interrupted write\n"
        raise Interrupted()

    monkeypatch.setattr(scheduler, "_ensure_run", interrupt)
    with pytest.raises(Interrupted):
        apply(workspace, value)
    with pytest.raises(scheduler.SchedulerError, match="drift"):
        reverse(workspace, {"receipt_dir": value["receipt_dir"]})
    assert workspace[-1].cron.endswith("unknown interrupted write\n")


@pytest.mark.parametrize(
    "broken",
    [
        {"slider-context": True},
        {"workflow": []},
        {"cb-repomemory": "bad"},
        ["broken"],
        {"evidence-selection-mode": "unknown"},
    ],
)
def test_explicit_owned_disable_does_not_consume_broken_choices_or_stage_run(
    workspace, broken
):
    initial = apply(workspace)
    runs = workspace[3] / scheduler.BASE / "runs"
    old = set(p.name for p in runs.iterdir())
    value = plan(workspace, config=broken, enable=False)
    assert value["manifest"] is None and value["config"] == {}
    preview = scheduler.public_preview(value)
    assert preview["jobs"] == [] and not preview["saved_settings_consumed"]
    assert "owner-command" not in json.dumps(preview)
    scheduler.preflight(
        value,
        value["preview_id"],
        current_config=broken,
        transport=workspace[-1],
        now=NOW,
    )
    disabled = apply(workspace, value, current_config=broken)
    assert set(p.name for p in runs.iterdir()) == old
    assert receipt(disabled)["run_id"] == initial["run_id"]
    assert not workspace[-1].enabled and not workspace[-1].active
    reverse(workspace, disabled)
    assert workspace[-1].enabled and workspace[-1].active


def test_exact_owned_manifest_can_finish_absent_staging_companion(workspace):
    value = plan(workspace)
    directory = workspace[3] / scheduler.BASE / "runs" / value["manifest"]["run_id"]
    directory.mkdir(parents=True)
    (directory / "manifest.json").write_bytes(
        scheduler._owned(value["manifest"], scheduler.RUN_OWNER)
    )
    apply(workspace, value)
    assert (directory / "workflow.json").read_bytes() == scheduler._encoded(
        value["config"]
    )


def test_disable_survives_invalid_saved_contract_and_missing_run_payload(workspace):
    initial = apply(workspace)
    run = workspace[3] / scheduler.BASE / "runs" / initial["run_id"]
    (run / "manifest.json").unlink()
    (workspace[2] / "workflow_contract.json").write_text("{malformed contract")
    value = plan(workspace, enable=False, config={"workflow": []})
    assert scheduler.public_preview(value)["jobs"] == []
    apply(workspace, value, current_config={"workflow": []})
    assert not workspace[-1].enabled and not workspace[-1].active


def test_reverse_restores_exact_supported_relative_enablement_link(workspace):
    initial = apply(workspace)
    link = workspace[3] / ".config/systemd/user/timers.target.wants" / scheduler.TIMER
    link.unlink()
    link.symlink_to("../" + scheduler.TIMER)
    prior = scheduler.inspect(workspace[3], transport=workspace[-1])
    disabled = apply(workspace, plan(workspace, enable=False))
    preview = scheduler.reverse(
        workspace[0],
        disabled["receipt_dir"],
        user_root=workspace[3],
        transport=workspace[-1],
    )
    assert preview["restoration"]["enablement_links"] == [
        {"path": str(link), "target": "../" + scheduler.TIMER}
    ]
    scheduler.reverse(
        workspace[0],
        disabled["receipt_dir"],
        preview["preview_id"],
        workspace[3],
        transport=workspace[-1],
    )
    assert os.readlink(link) == "../" + scheduler.TIMER
    assert (
        scheduler.inspect(workspace[3], transport=workspace[-1])["state_hash"]
        == prior["state_hash"]
    )
    assert receipt(initial)["state"] == "applied"


@pytest.mark.parametrize("name", [scheduler.SERVICE, "ownership.json"])
def test_read_only_owned_scheduler_files_require_review_without_overwrite(
    workspace, name
):
    apply(workspace)
    path = (
        owner(workspace)
        if name == "ownership.json"
        else workspace[3] / ".config/systemd/user" / name
    )
    before = path.read_bytes()
    path.chmod(0o400)
    with pytest.raises(scheduler.SchedulerError, match="Read-only"):
        plan(workspace, enable=False)
    assert path.read_bytes() == before and path.stat().st_mode & 0o777 == 0o400


def test_hourly_parent_discovery_is_explicit_and_preserves_only_new_purpose(workspace):
    root, immediate, runtime, home, transport = workspace
    (immediate / ".git").mkdir()
    value = plan(workspace)
    public = scheduler.public_preview(value)
    assert public["project_discovery"] == {
        "kind": "only_new_parent_discovery",
        "root": str(root),
        "includes_future_projects": True,
        "immediate_deployment_repos": [str(immediate)],
    }
    assert "project_discovery" not in value
    result = apply(workspace, value)
    # This existing selected project is already deployed. The new projects are
    # eligible only for the explicitly reviewed hourly parent discovery scope.
    (immediate / ".agents").mkdir()
    (immediate / ".agents/shield_config.json").write_text("{}")
    new = root / "new-project-after-review"
    (new / ".git").mkdir(parents=True)
    unselected = root / "not-in-immediate-deployment"
    (unselected / ".git").mkdir(parents=True)
    outside = root.parent / "outside-parent"
    (outside / ".git").mkdir(parents=True)
    (root / "linked-outside").symlink_to(outside, target_is_directory=True)
    manifest = home / scheduler.BASE / "runs" / result["run_id"] / "manifest.json"
    scheduler.run_manifest(manifest, "autosweep", transport=transport)
    argv = transport.calls[-1][0]
    assert argv[argv.index("-t") + 1] == str(root)
    assert "-o" in argv and "-r" not in argv
    assert not (manifest.parent / "repos.txt").exists()
    # Run only the real deployer's read-only discovery/OnlyNew selection
    # branch. No deployment, indexing, scheduler or profile operation can run.
    source = (runtime / "Deploy-Shield.sh").read_text()
    selection = source[
        source.index("gitFolders=()") : source.index(
            'echo -e "${GREEN}FOUND ${#gitFolders[@]} REPOSITORIES.${NC}"'
        )
    ]
    probe = (
        selection + '\nprintf "[TEST_SELECTED]\\n"; printf "%s\\0" "${gitFolders[@]}"\n'
    )
    output = subprocess.run(
        ["/bin/bash", "-c", probe],
        env={
            **os.environ,
            "TARGET_DIR": str(root),
            "REPO_LIST_FILE": "",
            "ONLY_NEW": "true",
            "GREEN": "",
            "CYAN": "",
            "NC": "",
        },
        capture_output=True,
        check=True,
        timeout=5,
    )
    discovered = output.stdout.split(b"[TEST_SELECTED]\n", 1)[1].split(b"\0")
    assert set(discovered) == {str(new).encode(), str(unselected).encode(), b""}
    assert str(immediate).encode() not in discovered
    assert str(outside).encode() not in discovered
    assert not any(b"linked-outside" in p for p in discovered)
