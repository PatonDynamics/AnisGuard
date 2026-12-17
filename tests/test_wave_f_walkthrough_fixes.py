#!/usr/bin/env python3
"""Wave F walkthrough regression tests: camelCase regex isolation, server.ps1 doctor repair, plugin cwd fallback."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from anisguard.core import adaptive_lod

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestAdaptiveLodCasualVsCamelCase:
    def test_casual_phrases_do_not_match_camelcase_cue(self) -> None:
        for phrase in (
            "thanks",
            "thanks looks great",
            "hey how are you",
            "sounds good to me",
            "cool all done now",
        ):
            assert adaptive_lod.is_substantive_technical_prompt(phrase) is False, phrase

    def test_real_camelcase_and_technical_prompts_still_match(self) -> None:
        for prompt in (
            "patchMappedIndexIncrementally",
            "inspect fetchNativeTools behavior",
            "Fix the AST invalidation query in repository_library.py",
            "why did gem-core timeout on mcp query",
        ):
            assert adaptive_lod.is_substantive_technical_prompt(prompt) is True, prompt


class TestServerPs1DoctorRepairParity:
    def test_server_ps1_declares_all_v35_routes_and_parses_strict_ps51(self) -> None:
        ps1_path = REPO_ROOT / "server.ps1"
        text = ps1_path.read_text(encoding="utf-8")
        for route in (
            "/api/transparency",
            "/api/doctor",
            "/api/doctor/repair",
            "/api/support-bundle",
            "/api/learning/undo",
            "/api/memory-factors",
        ):
            assert route in text, f"Missing route in server.ps1: {route}"
        if shutil.which("pwsh"):
            proc = subprocess.run(
                [
                    "pwsh",
                    "-NoProfile",
                    "-Command",
                    f"$e=$null; [System.Management.Automation.Language.Parser]::ParseFile('{ps1_path}',[ref]$null,[ref]$e) | Out-Null; if ($e.Count -gt 0) {{ $e | Write-Error; exit 1 }}",
                ],
                text=True,
                capture_output=True,
                timeout=15,
                check=False,
            )
            assert proc.returncode == 0, proc.stderr


class TestPluginCwdFallback:
    def test_mcp_app_server_resolves_repo_from_cwd_without_env(self) -> None:
        env = {
            "HOME": str(Path.home()),
            "PATH": os.environ.get("PATH", os.defpath),
            "ANISGUARD_OBSERVER_MODE": "1",
        }
        wire = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "wf-test", "version": "1"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "search_skill_vault",
                    "arguments": {"query": "C++17 BM25F", "limit": 2},
                },
            },
        ]
        proc = subprocess.run(
            [
                sys.executable,
                str(
                    REPO_ROOT
                    / "plugins"
                    / "anisguard-antigravity"
                    / "mcp_app_server.py"
                ),
            ],
            input="\n".join(json.dumps(m) for m in wire) + "\n",
            text=True,
            capture_output=True,
            cwd=REPO_ROOT,
            env=env,
            timeout=20,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        found = None
        for line in proc.stdout.splitlines():
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get("id") == 2:
                found = msg
                break
        assert found is not None and "error" not in found, found
