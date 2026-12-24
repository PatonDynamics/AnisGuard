"""Exercise real removers with inert scheduler siblings, never host schedules."""

import importlib.util
import json
import os
import queue
import shlex
import shutil
import subprocess
import threading
from pathlib import Path

import pytest
import tomllib

from anisguard.platform import antigravity_hooks, hook_harnesses

ROOT = Path(__file__).resolve().parents[1]
MARKED = (
    b"# User before\n<!-- ANISGUARD:BEGIN -->\nmanaged\n"
    b"<!-- ANISGUARD:END -->\n# User after\n"
)
PREFIX = "[DEACTIVATION_RESULT] "


def fixture_module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tests" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RemoverHarness:
    """Original plans and actual helpers; OS transport is always explicitly inert."""

    def __init__(self, tmp_path, platform, shared_runtime=None):
        self.platform = platform
        self.base = tmp_path / (".deactivation-fixture-" + platform)
        self.cache = {}
        self.process = None
        if platform == "bash":
            self.helper = fixture_module("test_scheduler_helpers").Harness(self.base)
            self.runtime, self.home = self.helper.runtime, self.helper.home
        else:
            fake = fixture_module("test_scheduler_helpers_ps")
            self.base.mkdir()
            self.workspace = fake.helper_workspace.__wrapped__(self.base)
            self.runtime = Path(self.workspace["runtime"])
            if shared_runtime is not None:
                for source_file in self.runtime.rglob("*"):
                    if source_file.is_file():
                        target_file = Path(shared_runtime) / source_file.relative_to(
                            self.runtime
                        )
                        target_file.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(source_file, target_file)
                self.runtime = Path(shared_runtime)
            self.home = Path(self.workspace["user_root"])
            source = str(self.runtime / "Remove-Shield.ps1").replace("'", "''")
            driver = self.base / "fixed-review-driver.ps1"
            driver.write_text(
                f"""$ErrorActionPreference='Stop'
[Console]::InputEncoding=[Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
. '{source}' -LibraryOnly
Add-Type -TypeDefinition @'
{fake.FAKE_COM}
'@
$service=[SchedulerFakeService]::new();$folder=$service.Folder
$transport=New-SchedulerComTransport $service '{fake.SID}'
$now='{fake.NOW}';$count=0
$runtime='{str(self.runtime).replace("'", "''")}'
$fixtureUserRoot='{str(self.home).replace("'", "''")}'
[Console]::Out.WriteLine('{{"fixture_ready":true}}');[Console]::Out.Flush()
while($null -ne ($line=[Console]::In.ReadLine())){{
    $count++
    $size=[Text.Encoding]::UTF8.GetByteCount($line)
    if($count -gt 64 -or $size -gt 524288){{throw 'bounded_fixture_limit'}}
    $inputRecord=Read-SchedulerJson $line
    try {{
        switch($inputRecord.op){{
            'dispatch' {{
                $packet=Invoke-DeactivationReviewRequest `
                    $inputRecord.request $transport $now
            }}
            'calls' {{$packet=@{{calls=@($folder.Calls)}}}}
            'fail' {{
                $folder.FailBefore=$inputRecord.failure
                $packet=@{{success=$true}}
            }}
            'seed' {{
                $p=Prepare-SchedulerTransaction `
                    $inputRecord.root @($inputRecord.repos) @{{}} `
                    $runtime $fixtureUserRoot $true 'windows_task' $transport $now
                $folder.ReceiptPath=$p.receipt_dir
                $packet=Apply-SchedulerTransaction $p $p.preview_id $transport $now
                $folder.ReceiptPath=$null
            }}
            default {{throw 'invalid_fixture_operation'}}
        }}
    }} catch {{
        $packet=@{{packet_kind='anisguard_deactivation_review';schema_version=1;
            success=$false;private_plan=$null;public=@{{success=$false;
                reason=$_.Exception.Message;files_applied=$false;
                scheduler_applied=$false}}}}
    }}
    [Console]::Out.WriteLine((ConvertTo-SchedulerCanonical $packet))
    [Console]::Out.Flush()
}}
""",
                encoding="utf-8",
            )
            self.process = subprocess.Popen(
                [
                    shutil.which("pwsh"),
                    "-NoProfile",
                    "-NonInteractive",
                    "-File",
                    str(driver),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.output = queue.Queue()
            self.errors = []

            def drain(stream, destination):
                for line in iter(stream.readline, b""):
                    assert len(line) <= 524288, "bounded fixture output exceeded"
                    destination(line)

            threading.Thread(
                target=drain, args=(self.process.stdout, self.output.put), daemon=True
            ).start()
            threading.Thread(
                target=drain,
                args=(self.process.stderr, self.errors.append),
                daemon=True,
            ).start()
            try:
                ready = json.loads(self.output.get(timeout=35))
            except queue.Empty:
                self.process.kill()
                self.process.wait(timeout=5)
                raise AssertionError(
                    "inert PowerShell fixture did not initialize"
                ) from None
            assert ready == {"fixture_ready": True}, ready

    def close(self):
        if self.process:
            self.process.stdin.close()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
            assert not self.errors, b"".join(self.errors).decode(errors="replace")

    def control(self, value):
        encoded = (
            json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
            + b"\n"
        )
        assert len(encoded) <= 524288
        self.process.stdin.write(encoded)
        self.process.stdin.flush()
        try:
            line = self.output.get(timeout=35)
        except queue.Empty:
            self.process.kill()
            raise AssertionError(
                "inert PowerShell fixture timed out: "
                + b"".join(self.errors).decode(errors="replace")
            ) from None
        return json.loads(line)

    def dispatch(self, request):
        if self.platform == "powershell":
            return self.control({"op": "dispatch", "request": request})
        result = subprocess.run(
            ["bash", str(self.runtime / "Remove-Shield.sh"), "--review-stdin"],
            input=json.dumps(request, ensure_ascii=False, allow_nan=False).encode(),
            capture_output=True,
            env=self.helper.environment,
            timeout=25,
        )
        assert not result.stderr, result.stderr.decode(errors="replace")
        packet = json.loads(result.stdout)
        assert result.returncode == (0 if packet["success"] else 1)
        return packet

    def mutations(self):
        if self.platform == "bash":
            return self.helper.mutations()
        return [
            c
            for c in self.control({"op": "calls"})["calls"]
            if c.startswith(("register", "remove", "enabled:"))
        ]

    def seed(self, target, repos):
        if self.platform == "powershell":
            result = self.control(
                {"op": "seed", "root": str(target), "repos": list(map(str, repos))}
            )
            assert result["success"], result
            return
        path = self.helper.review_file()
        issued = self.helper.run(
            "Enable-AutoShield.sh",
            "-t",
            target,
            "--user-root",
            self.home,
            "--plan-file",
            path,
        )
        applied = self.helper.run(
            "Enable-AutoShield.sh",
            "-t",
            target,
            "--user-root",
            self.home,
            "--plan-file",
            path,
            "--apply",
            issued["preview_id"],
        )
        assert applied["scheduler_applied"]

    def fail_schedule(self):
        if self.platform == "bash":
            self.helper.fake(failure="stop")
        else:
            assert self.control({"op": "fail", "failure": "remove"})["success"]

    def invoke(
        self,
        target=None,
        preview=False,
        token=None,
        reverse=None,
        repos=None,
        sweep_strays=False,
        force_target=False,
    ):
        if reverse is not None:
            target = Path(
                json.loads((Path(reverse) / "receipt.json").read_text())["target"]
            )
        target = Path(target)
        action = (
            ("reverse-preview" if preview else "reverse-apply")
            if reverse
            else ("preview" if preview else "apply")
        )
        request = {"action": action, "target": str(target), "user_root": str(self.home)}
        key = (str(target), str(reverse) if reverse else None)
        if preview:
            if reverse:
                request["receipt_dir"] = str(reverse)
            else:
                request["sweep_strays"] = sweep_strays
                if repos:
                    request["repos"] = Path(repos).read_text().splitlines()
                elif force_target:
                    request["repos"] = [str(target)]
        else:
            request.update(plan=self.cache.get(key), expected_id=token)
        packet = self.dispatch(request)
        assert packet["packet_kind"] == "anisguard_deactivation_review"
        assert packet["schema_version"] == 1
        if preview and packet["success"]:
            self.cache[key] = packet["private_plan"]
        public = packet["public"]
        result = subprocess.CompletedProcess(
            ["actual-remover", action],
            0 if packet["success"] else 1,
            PREFIX + json.dumps(public) + "\n",
            "",
        )
        return result, public


@pytest.fixture(params=("bash", "powershell"))
def remover(tmp_path, request):
    platform = request.param
    if platform == "powershell" and not shutil.which("pwsh"):
        pytest.skip("PowerShell is unavailable")
    harness = RemoverHarness(tmp_path, platform)
    yield harness.runtime, platform, harness.invoke
    harness.close()


def user_snapshot(root):
    return {
        p: p.read_bytes()
        for p in root.rglob("*")
        if p.is_file()
        and not any(
            part.startswith(".deactivation-fixture-")
            for part in p.relative_to(root).parts
        )
    }


def create_project(path, kind="git"):
    path.mkdir(parents=True)
    if kind == "git":
        (path / ".git").mkdir()
    elif kind == "worktree":
        (path / ".git").write_text("gitdir: /synthetic/worktree\n")
    else:
        (path / "package.json").write_text("{}")
    (path / "AGENTS.md").write_bytes(MARKED)
    (path / ".agents/memory").mkdir(parents=True)
    (path / ".agents/memory/episodic_memory.md").write_text("User memory\n")
    return path


def add_binding(project, runtime, platform):
    path = project / ".agents/mcp_config.json"
    entry = {
        "command": str(
            runtime / ("gem-core.exe" if platform == "powershell" else "gem-core")
        ),
        "args": ["mcp"],
        "cwd": str(project),
        "env": {"ANISGUARD_REPO_ROOT": str(project)},
    }
    path.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "anisguard-memory": entry,
                    "user-server": {"command": "preserve"},
                },
                "user": "keep",
            }
        )
    )
    return path


@pytest.mark.parametrize("kind", ("git", "worktree", "manifest"))
def test_root_targets_preview_apply_reverse_and_preserve_unrelated_data(
    tmp_path, remover, kind
):
    runtime, platform, invoke = remover
    project = create_project(tmp_path / "project", kind)
    binding = add_binding(project, runtime, platform)
    (project / ".codex").mkdir()
    (project / ".codex/config.toml").write_text(
        '[mcp_servers.anisguard]\ncommand="preserved"\n'
    )
    before = {p: p.read_bytes() for p in project.rglob("*") if p.is_file()}
    result, preview = invoke(project, preview=True)
    assert result.returncode == 0 and preview["success"]
    assert preview["repos"] == [str(project)]
    assert preview["changed_files"] == 2
    assert {p: p.read_bytes() for p in before} == before
    assert invoke.__self__.mutations() == []
    assert not (project / ".anisguard-deactivation-recovery").exists()
    result, applied = invoke(project, token=preview["preview_id"])
    assert result.returncode == 0 and applied["deactivated"]
    assert invoke.__self__.mutations() == []
    assert (project / "AGENTS.md").read_bytes() == b"# User before\n# User after\n"
    assert json.loads(binding.read_text())["mcpServers"] == {
        "user-server": {"command": "preserve"}
    }
    assert (project / ".codex/config.toml").read_bytes() == before[
        project / ".codex/config.toml"
    ]
    receipt = Path(applied["receipt_dir"])
    assert json.loads((receipt / "receipt.json").read_text())["state"] == "applied"
    _, reverse_preview = invoke(reverse=receipt, preview=True)
    result, restored = invoke(reverse=receipt, token=reverse_preview["preview_id"])
    assert result.returncode == 0 and restored["reversed"]
    assert {p: p.read_bytes() for p in before} == before
    assert list(receipt.glob("reverse-*/*.displaced"))
    assert invoke.__self__.mutations() == []
    result, repeated = invoke(reverse=receipt, token=reverse_preview["preview_id"])
    assert result.returncode != 0 and not repeated["success"]


def add_claude(project, runtime, platform):
    """Connect Claude Code beside an owner's own server, permission and hooks."""
    command = runtime / ("gem-core.exe" if platform == "powershell" else "gem-core")
    entry = {
        "type": "stdio",
        "command": str(command),
        "args": ["mcp"],
        "env": {
            "ANISGUARD_REPO_ROOT": str(project),
            "ANISGUARD_RUNTIME_ROOT": str(runtime),
            "GEM_CORE_INDEX_PATH": str(project / ".agents/anisguard-claude-index.bin"),
        },
    }
    servers = {"mine": {"command": "keep"}, "anisguard-memory": entry}
    server_file = project / ".mcp.json"
    server_file.write_text(json.dumps({"mcpServers": servers, "note": "keep"}))
    capture = hook_harnesses.build_capture_command(
        "/deleted/anisguard-v1.0.0-1", project, "claude_code", "Stop"
    )
    own = {"type": "command", "command": "python3 /my/hook_capture.py claude_code"}
    ours = {"type": "command", "command": f"{capture} || exit 1"}
    settings = project / ".claude/settings.local.json"
    settings.parent.mkdir()
    settings.write_text(
        json.dumps(
            {
                "permissions": {"allow": ["Bash(npm test)"]},
                "hooks": {
                    "Stop": [{"hooks": [own, ours]}],
                    "PreCompact": [{"hooks": [ours]}],
                },
            }
        )
    )
    return server_file, settings, own


def test_claude_code_is_detached_and_restored_with_everything_else(tmp_path, remover):
    runtime, platform, invoke = remover
    project = create_project(tmp_path / "project")
    server_file, settings, own = add_claude(project, runtime, platform)
    before = {p: p.read_bytes() for p in (server_file, settings)}
    _, preview = invoke(project, preview=True)
    # The hooks need Linux, so only the Linux remover handles their file.
    hooks_managed = platform == "bash"
    assert preview["changed_files"] == (3 if hooks_managed else 2), preview
    result, applied = invoke(project, token=preview["preview_id"])
    assert result.returncode == 0 and applied["deactivated"], applied
    assert json.loads(server_file.read_text()) == {
        "mcpServers": {"mine": {"command": "keep"}},
        "note": "keep",
    }
    if hooks_managed:
        assert json.loads(settings.read_text()) == {
            "permissions": {"allow": ["Bash(npm test)"]},
            "hooks": {"Stop": [{"hooks": [own]}]},
        }
    receipt = applied["receipt_dir"]
    _, reviewed = invoke(reverse=receipt, preview=True)
    result, restored = invoke(reverse=receipt, token=reviewed["preview_id"])
    assert result.returncode == 0 and restored["success"], restored
    assert {p: p.read_bytes() for p in before} == before


CODEX_OWNER = """# My settings
model = "mine"

"""
CODEX_TAIL = """# My own server
[mcp_servers.mine]
command = "keep"

[mcp_servers.mine.env]
NOTE = "anisguard is mentioned here"
"""


def codex_block(project, runtime, command):
    env = {
        "ANISGUARD_REPO_ROOT": str(project),
        "ANISGUARD_RUNTIME_ROOT": str(runtime),
    }
    entries = ", ".join(f"{k} = {json.dumps(v)}" for k, v in env.items())
    return (
        "# BEGIN ANISGUARD MANAGED MCP\n[mcp_servers.anisguard]\n"
        f'command = {json.dumps(str(command))}\nargs = ["mcp"]\n'
        f"cwd = {json.dumps(str(project))}\nenv = {{ {entries} }}\n"
        "# END ANISGUARD MANAGED MCP\n\n"
    )


def codex_tables(project, runtime):
    """Entries for this installation that setup wrote without markers."""
    release = runtime / "runtime/releases/anisguard-v1.0.0-1"
    engine, host = release / "gem-core", release / "context_controller_host.py"
    return (
        "# A second project, read from this one.\n[mcp_servers.anisguard_other]\n"
        f'command = {json.dumps(str(engine))}\nargs = ["mcp"]\n'
        'cwd = "/another/project"\n\n'
        "[mcp_servers.anisguard-experimental-controller-host]\n"
        'command = "python3"\nargs = [\n'
        f'  "-B", {json.dumps(str(host))},\n  "--repo", {json.dumps(str(project))},\n]\n'
        '\n[mcp_servers.anisguard-experimental-controller-host.env]\nA = "1"\n\n'
        "[mcp_servers.anisguard-experimental-controller-host.tools.run]\n"
        'approval_mode = "approve"\n\n'
    )


def add_codex_and_antigravity(project, runtime, platform):
    """Connect both clients beside the owner's own server and hooks."""
    linux = platform == "bash"
    config = project / ".codex/config.toml"
    config.parent.mkdir()
    engine = runtime / ("gem-core" if linux else "gem-core.exe")
    config.write_text(
        CODEX_OWNER
        + codex_block(project, runtime, engine)
        + (codex_tables(project, runtime) if linux else "")
        + CODEX_TAIL
    )
    own = {"type": "command", "command": "python3 /mine/hook_capture.py --host codex"}
    startup = f"python3 -B {runtime}/scripts/ordinary_chat_context.py"
    release = "/deleted/runtime/releases/anisguard-v1.0.0-1"

    def rendered(harness, **extra):
        return hook_harnesses.render_harness_hooks(
            harness,
            project,
            release,
            startup_command=f"python3 -B {release}/scripts/ordinary_chat_context.py "
            f"{harness} --repo {shlex.quote(str(project))} --runtime {release}",
            **extra,
        )

    codex = rendered("codex")
    codex["hooks"]["Stop"][0]["hooks"].insert(0, own)
    codex_hooks = project / ".codex/hooks.json"
    codex_hooks.write_text(json.dumps({"description": "mine", **codex}))
    groups = {"my-hooks": {"enabled": True, "Stop": [own]}}
    groups["anisguard-owner-control-v1"] = {"enabled": True, "Stop": [{**own}]}
    if linux:
        guard = f"{release}/scripts/antigravity_workflow_guard_v2.py"
        groups |= rendered(
            "antigravity",
            pre_invocation_command=startup.replace(str(runtime), release)
            + f" antigravity --repo {shlex.quote(str(project))} --runtime {release}"
            " --allow-pre-invocation",
            workflow_guard_path=guard,
        )
    antigravity = project / ".agents/hooks.json"
    antigravity.write_text(json.dumps(groups))
    return config, codex_hooks, antigravity, own


def test_codex_and_antigravity_are_detached_and_restored(tmp_path, remover):
    runtime, platform, invoke = remover
    project = create_project(tmp_path / "my project")
    *paths, own = add_codex_and_antigravity(project, runtime, platform)
    config, codex_hooks, antigravity = paths
    before = {path: path.read_bytes() for path in paths}
    _, preview = invoke(project, preview=True)
    # Codex hooks and the startup hooks need Linux, as with Claude Code.
    linux = platform == "bash"
    assert preview["changed_files"] == (4 if linux else 3), preview
    result, applied = invoke(project, token=preview["preview_id"])
    assert result.returncode == 0 and applied["deactivated"], applied
    left = config.read_text()
    assert left.startswith(CODEX_OWNER) and left.endswith(CODEX_TAIL)
    assert tomllib.loads(left) == tomllib.loads(CODEX_OWNER + CODEX_TAIL)
    assert "MANAGED MCP" not in left
    if linux:
        assert json.loads(codex_hooks.read_text()) == {
            "description": "mine",
            "hooks": {"Stop": [{"hooks": [own]}]},
        }
    assert json.loads(antigravity.read_text()) == {
        "my-hooks": {"enabled": True, "Stop": [own]}
    }
    receipt = applied["receipt_dir"]
    _, reviewed = invoke(reverse=receipt, preview=True)
    result, restored = invoke(reverse=receipt, token=reviewed["preview_id"])
    assert result.returncode == 0 and restored["success"], restored
    assert {path: path.read_bytes() for path in paths} == before


@pytest.mark.parametrize(
    "name,content",
    [
        (".codex/config.toml", "broken = ["),
        (".codex/config.toml", "[mcp_servers.anisguard]\nenabled = false\n"),
        # Another installation, or a server the owner wrote with the same name.
        (".codex/config.toml", '[mcp_servers.anisguard]\ncommand = "/x/gem-core"\n'),
        (".mcp.json", '{"mcpServers": {"anisguard-x": {"command": "/x/gem-core"}}}'),
        (".codex/hooks.json", "{broken"),
        (".codex/hooks.json", '{"hooks": {"Stop": "mine"}}'),
        (".agents/hooks.json", "{broken"),
        (".agents/hooks.json", '{"mine": {"enabled": true, "Stop": []}}'),
    ],
)
def test_unrelated_client_files_never_block_deactivation(
    tmp_path, remover, name, content
):
    _, _, invoke = remover
    project = create_project(tmp_path / "project")
    path = project / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(content)
    _, preview = invoke(project, preview=True)
    result, applied = invoke(project, token=preview["preview_id"])
    assert result.returncode == 0 and applied["deactivated"], applied
    assert path.read_text() == content


def test_a_marked_codex_block_from_a_moved_installation_is_removed(tmp_path, remover):
    _, platform, invoke = remover
    project = create_project(tmp_path / "project")
    path = project / ".codex/config.toml"
    path.parent.mkdir()
    old = "/old/place/" + ("gem-core" if platform == "bash" else "gem-core.exe")
    path.write_text(CODEX_OWNER + codex_block(project, "/old/place", old) + CODEX_TAIL)
    _, preview = invoke(project, preview=True)
    result, applied = invoke(project, token=preview["preview_id"])
    assert result.returncode == 0 and applied["deactivated"], applied
    assert (
        "MANAGED MCP" not in path.read_text() and "/old/place" not in path.read_text()
    )


@pytest.mark.parametrize("name", [".agents/mcp_config.json", ".mcp.json"])
def test_servers_with_another_anisguard_name_are_detached(tmp_path, remover, name):
    runtime, platform, invoke = remover
    if platform == "powershell":
        pytest.skip("Windows setup writes only the standard server name")
    project = create_project(tmp_path / "project")
    path = project / name
    ours = {"command": str(runtime / "gem-core"), "args": ["mcp"]}
    servers = {"anisguard-other": ours, "mine": {"command": "keep"}}
    path.write_text(json.dumps({"mcpServers": servers}))
    _, preview = invoke(project, preview=True)
    result, applied = invoke(project, token=preview["preview_id"])
    assert result.returncode == 0 and applied["deactivated"], applied
    assert json.loads(path.read_text()) == {"mcpServers": {"mine": servers["mine"]}}


def test_the_antigravity_group_name_matches_its_manager():
    assert hook_harnesses.OWNER_CONTROL_HOOK == antigravity_hooks.MANAGED_HOOK


@pytest.mark.parametrize(
    "content",
    [
        # Ours, but written in a way that cannot be cut out line by line.
        'mcp_servers = { anisguard = { command = "ENGINE", args = ["mcp"] } }\n',
        # Markers inside a text value are data.
        'note = """\n# BEGIN ANISGUARD MANAGED MCP\n# END ANISGUARD MANAGED MCP\n"""\n',
    ],
)
def test_uncertain_codex_entries_need_review(tmp_path, remover, content):
    runtime, platform, invoke = remover
    if platform == "powershell":
        pytest.skip("Windows setup writes only the marked Codex block")
    project = create_project(tmp_path / "project")
    path = project / ".codex/config.toml"
    path.parent.mkdir()
    path.write_text(content.replace("ENGINE", str(runtime / "gem-core")))
    before = user_snapshot(tmp_path)
    result, refused = invoke(project, preview=True)
    assert result.returncode != 0 and not refused["success"], refused
    assert user_snapshot(tmp_path) == before


def test_linked_claude_files_are_left_alone(tmp_path, remover):
    """AnisGuard never writes through a link, so a linked file cannot hold it."""
    _, _, invoke = remover
    project, shared = create_project(tmp_path / "project"), tmp_path / "shared"
    shared.mkdir()
    (shared / "settings.local.json").write_text('{"note":"anisguard"}')
    (shared / "servers.json").write_text('{"mcpServers":{"mine":{}}}')
    (project / ".claude").symlink_to(shared, target_is_directory=True)
    (project / ".mcp.json").symlink_to(shared / "servers.json")
    before = {path: path.read_bytes() for path in shared.iterdir()}
    _, preview = invoke(project, preview=True)
    result, applied = invoke(project, token=preview["preview_id"])
    assert result.returncode == 0 and applied["deactivated"], applied
    assert {path: path.read_bytes() for path in before} == before
    assert (project / ".mcp.json").is_symlink()


def test_a_project_using_a_sealed_release_can_be_deactivated(tmp_path, remover):
    runtime, platform, invoke = remover
    if platform == "powershell":
        pytest.skip("Sealed releases need Linux")
    project = create_project(tmp_path / "project")
    binding = add_binding(project, runtime, platform)

    def use(release):
        config = json.loads(binding.read_text())
        entry = config["mcpServers"]["anisguard-memory"]
        entry["command"] = str(release / "gem-core")
        entry["env"]["ANISGUARD_RUNTIME_ROOT"] = str(release)
        binding.write_text(json.dumps(config))

    use(tmp_path / "elsewhere/runtime/releases/anisguard-v1.0.0-1")
    result, _ = invoke(project, preview=True)
    assert result.returncode != 0, "another installation's release needs review"
    use(runtime / "runtime/releases/anisguard-v1.0.0-1")
    _, preview = invoke(project, preview=True)
    result, applied = invoke(project, token=preview["preview_id"])
    assert result.returncode == 0 and applied["deactivated"], applied
    assert list(json.loads(binding.read_text())["mcpServers"]) == ["user-server"]


def test_a_claude_server_we_did_not_write_needs_review(tmp_path, remover):
    _, _, invoke = remover
    project = create_project(tmp_path / "project")
    path = project / ".mcp.json"
    path.write_text('{"mcpServers":{"anisguard-memory":{"command":"/my/server"}}}')
    before = user_snapshot(tmp_path)
    result, refused = invoke(project, preview=True)
    assert result.returncode != 0 and not refused["success"]
    assert user_snapshot(tmp_path) == before


@pytest.mark.parametrize("content", ["{broken", '{"mcpServers": {"mine": {}}}', "[]"])
def test_an_unrelated_claude_file_never_blocks_deactivation(tmp_path, remover, content):
    _, _, invoke = remover
    project = create_project(tmp_path / "project")
    (project / ".claude").mkdir()
    files = [project / ".mcp.json", project / ".claude/settings.local.json"]
    for path in files:
        path.write_text(content)
    _, preview = invoke(project, preview=True)
    result, applied = invoke(project, token=preview["preview_id"])
    assert result.returncode == 0 and applied["deactivated"], applied
    assert [path.read_text() for path in files] == [content, content]


@pytest.mark.parametrize(
    "case",
    (
        "target_link",
        "ancestor_link",
        "file_link",
        "file_hardlink",
        "missing_end",
        "duplicate_block",
        "invalid_json",
        "duplicate_json",
        "unowned_mcp",
        "read_only",
    ),
)
def test_unsafe_previews_fail_without_changing_files_or_schedules(
    tmp_path, remover, case
):
    runtime, platform, invoke = remover
    project = create_project(tmp_path / "project")
    target = project
    agents = project / "AGENTS.md"
    if case == "target_link":
        target = tmp_path / "linked-project"
        target.symlink_to(project, target_is_directory=True)
    elif case == "ancestor_link":
        external = tmp_path / "external-agents"
        external.mkdir()
        (project / ".agents/memory/episodic_memory.md").unlink()
        (project / ".agents/memory").rmdir()
        (project / ".agents").rmdir()
        (project / ".agents").symlink_to(external, target_is_directory=True)
    elif case == "file_link":
        external = tmp_path / "external-AGENTS.md"
        external.write_bytes(MARKED)
        agents.unlink()
        agents.symlink_to(external)
    elif case == "file_hardlink":
        os.link(agents, tmp_path / "external-AGENTS.md")
    elif case == "missing_end":
        agents.write_bytes(MARKED.replace(b"<!-- ANISGUARD:END -->", b""))
    elif case == "duplicate_block":
        agents.write_bytes(MARKED + MARKED)
    elif case in ("invalid_json", "duplicate_json", "unowned_mcp"):
        binding = add_binding(project, runtime, platform)
        if case == "invalid_json":
            binding.write_text("{broken")
        elif case == "duplicate_json":
            binding.write_text('{"user":"one","user":"two","mcpServers":{}}')
        else:
            payload = json.loads(binding.read_text())
            payload["mcpServers"]["anisguard-memory"]["command"] = "/unrelated/server"
            binding.write_text(json.dumps(payload))
    else:
        agents.chmod(0o444)
    before = user_snapshot(tmp_path)
    result, refused = invoke(target, preview=True)
    assert result.returncode != 0 and not refused["success"]
    assert {p: p.read_bytes() for p in before} == before
    assert invoke.__self__.mutations() == []
    assert not (project / ".anisguard-deactivation-recovery").exists()


@pytest.mark.parametrize(
    "case", ("changed_content", "new_file", "missing_token", "wrong_token")
)
def test_apply_refuses_stale_or_missing_preview_before_mutation(
    tmp_path, remover, case
):
    runtime, _, invoke = remover
    project = create_project(tmp_path / "project")
    _, preview = invoke(project, preview=True)
    token = preview["preview_id"]
    if case == "changed_content":
        (project / "AGENTS.md").write_bytes(
            MARKED.replace(b"managed", b"user changed after preview")
        )
    elif case == "new_file":
        (project / ".aiexclude").write_text("User newly created this file\n")
    elif case == "missing_token":
        token = None
    else:
        token = "0" * 64
    before = {p: p.read_bytes() for p in project.rglob("*") if p.is_file()}
    result, refused = invoke(project, token=token)
    assert result.returncode != 0 and not refused["success"]
    assert {p: p.read_bytes() for p in before} == before
    assert invoke.__self__.mutations() == []
    assert not (project / ".anisguard-deactivation-recovery").exists()


def test_selected_repository_is_the_only_target_and_reverse_refuses_drift(
    tmp_path, remover
):
    runtime, _, invoke = remover
    projects = tmp_path / "projects"
    first = create_project(projects / "first")
    other = create_project(projects / "other")
    selected = tmp_path / "selected.txt"
    selected.write_text(str(first) + "\n")
    _, preview = invoke(projects, preview=True, repos=selected)
    assert preview["repos"] == [str(first)]
    _, applied = invoke(projects, token=preview["preview_id"], repos=selected)
    assert applied["success"]
    assert (other / "AGENTS.md").read_bytes() == MARKED
    target = first / "AGENTS.md"
    target.write_text("User edits after deactivation\n")
    result, refused = invoke(reverse=applied["receipt_dir"], preview=True)
    assert result.returncode != 0 and not refused["success"]
    assert target.read_text() == "User edits after deactivation\n"


def test_repeated_apply_reports_no_file_changes(tmp_path, remover):
    _, _, invoke = remover
    project = create_project(tmp_path / "project")
    _, preview = invoke(project, preview=True)
    _, applied = invoke(project, token=preview["preview_id"])
    assert applied["success"]
    _, preview = invoke(project, preview=True)
    result, noop = invoke(project, token=preview["preview_id"])
    assert result.returncode == 0 and noop["success"]
    assert noop.get("changed_files", 0) == 0 and not noop.get("deactivated", False)
    assert (
        noop["no_change"]
        and not noop["files_applied"]
        and not noop["scheduler_applied"]
    )
    assert noop["outcome"] == "no_changes" and noop["receipt_dir"] is None


def test_scheduler_failure_is_not_reported_as_success(tmp_path, remover):
    _, platform, invoke = remover
    project = create_project(tmp_path / "project")
    harness = invoke.__self__
    harness.seed(project, [project])
    _, preview = invoke(project, preview=True)
    assert preview["scheduler"]["root"] == str(project)
    harness.fail_schedule()
    result, failure = invoke(project, token=preview["preview_id"])
    assert result.returncode != 0 and not failure["success"]
    assert failure["scheduler_applied"] is False
    receipt = Path(failure["receipt_dir"])
    record = json.loads((receipt / "receipt.json").read_text())
    assert record["scheduler_followup"]["state"] == "failed"
    assert record["state"] == ("failed" if platform == "powershell" else "applied")
    assert Path(failure["scheduler_failure"]["receipt_dir"]) != receipt
    if platform == "powershell":
        assert not failure["files_applied"]
        assert (project / "AGENTS.md").read_bytes() == MARKED
    else:
        assert failure["files_may_have_changed"]
        assert (project / "AGENTS.md").read_bytes() == b"# User before\n# User after\n"
    _, reviewed = invoke(reverse=receipt, preview=True)
    result, restored = invoke(reverse=receipt, token=reviewed["preview_id"])
    assert result.returncode == 0 and restored["success"]
    assert restored["scheduler_applied"] is False
    assert restored["schedulerUndo"] is not None
    assert (project / "AGENTS.md").read_bytes() == MARKED


def test_utf8_bom_crlf_and_empty_postimage_preserve_bytes(tmp_path, remover):
    _, _, invoke = remover
    project = create_project(tmp_path / "project")
    agents = project / "AGENTS.md"
    agents.write_bytes(b"\xef\xbb\xbf" + MARKED.replace(b"\n", b"\r\n"))
    ignore = project / ".copilotignore"
    ignore.write_bytes(
        b"# ANISGUARD:COPILOTIGNORE:BEGIN\nmanaged/\n# ANISGUARD:COPILOTIGNORE:END\n"
    )
    before = {agents: agents.read_bytes(), ignore: ignore.read_bytes()}
    _, preview = invoke(project, preview=True)
    result, applied = invoke(project, token=preview["preview_id"])
    assert result.returncode == 0 and applied["success"]
    assert agents.read_bytes() == b"\xef\xbb\xbf# User before\r\n# User after\r\n"
    assert ignore.exists() and ignore.read_bytes() == b""
    _, reviewed = invoke(reverse=applied["receipt_dir"], preview=True)
    result, restored = invoke(
        reverse=applied["receipt_dir"], token=reviewed["preview_id"]
    )
    assert result.returncode == 0 and restored["success"]
    assert {p: p.read_bytes() for p in before} == before


@pytest.mark.parametrize(
    "case",
    ("missing_scheduler", "linked_scheduler", "linked_recovery", "file_recovery"),
)
def test_invalid_scheduler_or_recovery_location_refuses_preview(
    tmp_path, remover, case
):
    runtime, platform, invoke = remover
    project = create_project(tmp_path / "project")
    helper = runtime / (
        "Enable-AutoShield.ps1" if platform == "powershell" else "Enable-AutoShield.sh"
    )
    recovery = project / ".anisguard-deactivation-recovery"
    if case == "missing_scheduler":
        helper.unlink()
    elif case == "linked_scheduler":
        external = tmp_path / "external-scheduler"
        external.write_text("exit 0\n")
        helper.unlink()
        helper.symlink_to(external)
    elif case == "linked_recovery":
        external = tmp_path / "external-recovery"
        external.mkdir()
        recovery.symlink_to(external, target_is_directory=True)
    else:
        recovery.write_text("User-owned file\n")
    before = (project / "AGENTS.md").read_bytes()
    result, refused = invoke(project, preview=True)
    assert result.returncode != 0 and not refused["success"]
    assert (project / "AGENTS.md").read_bytes() == before
    assert invoke.__self__.mutations() == []
