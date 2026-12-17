"""Two-machine in-house sync contract and Windows testbed preflight regressions.

Simulates Machine A (Linux checkout) and Machine B (isolated second-machine clone)
both collaborating through one shared bare Git repository while keeping local
.agents/ runtime state, HeLa association state, and native MCP indexes isolated.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from scripts import windows_testbed_preflight as preflight

ROOT = Path(__file__).resolve().parents[1]
NATIVE_BIN = ROOT / "gem-core"


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
        timeout=20,
    )
    return proc.stdout.strip()


def _mcp_exchange(repo: Path, requests: list[dict]) -> list[dict]:
    assert NATIVE_BIN.is_file(), "gem-core binary must be built for native sync proof"
    payload = "\n".join(json.dumps(req) for req in requests) + "\n"
    env = dict(os.environ)
    env["ANISGUARD_REPO_ROOT"] = str(repo)
    env["ANISGUARD_HELA_MODE"] = "learn"
    env["GEM_CORE_INDEX_PATH"] = str(repo / ".agents" / "anisguard-sync-index.bin")
    env["ANISGUARD_HELA_STATE_PATH"] = str(
        repo / ".agents" / "anisguard-hela-state-v2.txt"
    )
    proc = subprocess.run(
        [str(NATIVE_BIN), "mcp"],
        cwd=str(repo),
        env=env,
        input=payload,
        capture_output=True,
        text=True,
        timeout=20,
        check=True,
    )
    responses = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        responses.append(json.loads(line))
    return responses


def _init_machine_git_identity(repo: Path, name: str, email: str) -> None:
    _git(repo, "config", "user.name", name)
    _git(repo, "config", "user.email", email)


def test_two_machines_contribute_to_one_shared_repo_without_clobbering_local_state(
    tmp_path: Path,
) -> None:
    bare = tmp_path / "inhouse-shared.git"
    bare.mkdir()
    _git(bare, "init", "--bare", "-b", "main")

    machine_a = tmp_path / "machine-a-linux"
    machine_b = tmp_path / "machine-b-windows"

    # Seed Machine A with a realistic cross-OS .gitignore and shared source file.
    machine_a.mkdir()
    _git(machine_a, "init")
    _init_machine_git_identity(machine_a, "Machine A", "machine-a@local.test")
    (machine_a / ".gitignore").write_text(
        ".agents/*\n"
        "!.agents/agents/\n"
        "!.agents/agents/**\n"
        "!.agents/skills/\n"
        "!.agents/skills/**\n"
        ".codex/recovery/\n"
        "/.codex/config.toml\n"
        "release-bundle/\n"
        "/runtime/releases/\n",
        encoding="utf-8",
    )
    (machine_a / "algorithm.py").write_text(
        "def score_signal(weight: float) -> float:\n    return weight * 1.5\n",
        encoding="utf-8",
    )
    _git(machine_a, "add", ".gitignore", "algorithm.py")
    _git(machine_a, "commit", "-m", "Initial shared algorithm")
    _git(machine_a, "branch", "-M", "main")
    _git(machine_a, "remote", "add", "origin", str(bare))
    _git(machine_a, "push", "-u", "origin", "main")

    # Machine B clones cleanly from the shared in-house bare repo.
    _git(tmp_path, "clone", str(bare), str(machine_b))
    _init_machine_git_identity(machine_b, "Machine B", "machine-b@local.test")

    # Give each machine distinct machine-local configs and local episodic memory.
    for machine, label, home_path in (
        (machine_a, "linux-host", "/path/to/your/checkout"),
        (machine_b, "windows-vm", r"/path/to/your/checkout"),
    ):
        (machine / ".codex").mkdir(exist_ok=True)
        (machine / ".codex" / "config.toml").write_text(
            f'cwd = "{home_path}"\n', encoding="utf-8"
        )
        mem_dir = machine / ".agents" / "memory"
        mem_dir.mkdir(parents=True, exist_ok=True)
        (mem_dir / "core_memory.md").write_text(
            f"# Core Memory ({label})\n- Local machine identity: {label}\n",
            encoding="utf-8",
        )
        (mem_dir / "episodic_memory.md").write_text(
            f"# Episodic Memory ({label})\n- Local milestone on {label}\n",
            encoding="utf-8",
        )
        (mem_dir / "archival_memory.md").write_text(
            "# Archival Memory\n", encoding="utf-8"
        )

    # Both machines stay clean in git status despite divergent local configs & memory.
    assert _git(machine_a, "status", "--short") == ""
    assert _git(machine_b, "status", "--short") == ""

    # Machine A contributes an algorithm improvement and pushes to the shared repo.
    (machine_a / "algorithm.py").write_text(
        "def score_signal(weight: float, bonus: float = 0.25) -> float:\n"
        "    return (weight * 1.5) + bonus\n",
        encoding="utf-8",
    )
    _git(machine_a, "add", "algorithm.py")
    _git(machine_a, "commit", "-m", "Add bonus term from Machine A")
    _git(machine_a, "push", "origin", "main")

    # Machine B pulls Machine A's improvement and adds its own module without conflicts.
    _git(machine_b, "pull", "--ff-only", "origin", "main")
    assert "bonus: float = 0.25" in (machine_b / "algorithm.py").read_text(
        encoding="utf-8"
    )
    (machine_b / "windows_adapter.py").write_text(
        "def normalize_win_path(raw: str) -> str:\n"
        "    return raw.replace('\\\\', '/')\n",
        encoding="utf-8",
    )
    _git(machine_b, "add", "windows_adapter.py")
    _git(machine_b, "commit", "-m", "Add Windows path adapter from Machine B")
    _git(machine_b, "push", "origin", "main")

    # Machine A pulls Machine B's contribution; both machines retain their own local state.
    _git(machine_a, "pull", "--ff-only", "origin", "main")
    assert (machine_a / "windows_adapter.py").is_file()
    assert "linux-host" in (machine_a / ".agents/memory/core_memory.md").read_text(
        encoding="utf-8"
    )
    assert "windows-vm" in (machine_b / ".agents/memory/core_memory.md").read_text(
        encoding="utf-8"
    )
    assert "/path/to/your/home/" in (machine_a / ".codex/config.toml").read_text(
        encoding="utf-8"
    )
    assert r"/path/to/your/home" in (machine_b / ".codex/config.toml").read_text(
        encoding="utf-8"
    )

    # Both machines independently run native gem-core MCP retrieval against the merged code.
    if NATIVE_BIN.is_file():
        for machine, expected_machine_token in (
            (machine_a, "linux-host"),
            (machine_b, "windows-vm"),
        ):
            resps = _mcp_exchange(
                machine,
                [
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2024-11-05",
                            "capabilities": {},
                            "clientInfo": {"name": "sync-test", "version": "1.0"},
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "query_memory",
                            "arguments": {
                                "repo_scope": str(machine),
                                "query": "normalize_win_path score_signal",
                                "tier": "all",
                                "max_results": 5,
                            },
                        },
                    },
                ],
            )
            assert len(resps) == 2
            query_text = json.dumps(resps[1])
            assert (
                "normalize_win_path" in query_text or "windows_adapter.py" in query_text
            )
            assert expected_machine_token in (
                machine / ".agents/memory/core_memory.md"
            ).read_text(encoding="utf-8")
            # Generated native indexes stay untracked on both machines.
            assert _git(machine, "status", "--short") == ""

    # Preflight audit confirms Machine A is completely clean for private sync.
    sync_report = preflight.inspect_repo_sync_readiness(machine_a)
    assert sync_report["clean_for_two_machine_sync"] is True
    assert sync_report["upload_blockers"] == []
    assert sync_report["machine_local_tracked"] == []


def test_preflight_flags_tracked_machine_local_config_and_secrets(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "dirty-sync-repo"
    repo.mkdir()
    _git(repo, "init")
    _init_machine_git_identity(repo, "Test", "test@local.test")
    (repo / ".codex").mkdir()
    (repo / ".codex" / "config.toml").write_text(
        'cwd = "/path/to/your/home/project"\n', encoding="utf-8"
    )
    (repo / ".env").write_text("SECRET_TOKEN=example\n", encoding="utf-8")
    _git(repo, "add", ".codex/config.toml", ".env")
    _git(repo, "commit", "-m", "Accidental local config and secret")

    report = preflight.inspect_repo_sync_readiness(repo)
    assert report["ready_for_private_sync_without_blockers"] is False
    assert report["clean_for_two_machine_sync"] is False
    assert ".env" in report["secret_named_tracked"]
    assert any(
        item["path"] == ".codex/config.toml" and item["contains_absolute_home_path"]
        for item in report["machine_local_tracked"]
    )

    # CLI returns non-zero when blockers exist.
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/windows_testbed_preflight.py"),
            "--repo",
            str(repo),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    assert proc.returncode == 1
    parsed = json.loads(proc.stdout)
    assert parsed["read_only"] is True
    assert ".env" in parsed["repository"]["secret_named_tracked"]
