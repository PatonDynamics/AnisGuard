"""Tests & ON/OFF ablation checks for harvested nuance gems and Two-Door MCP."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from anisguard.core import adaptive_lod, nuance_harvest

REPO_ROOT = Path(__file__).resolve().parent.parent


def _call_cpp_mcp(profile: str, calls: list[dict]) -> list[dict]:
    env = dict(os.environ)
    env["ANISGUARD_MCP_PROFILE"] = profile
    env["ANISGUARD_OBSERVER_MODE"] = "1"
    proc = subprocess.Popen(
        [str(REPO_ROOT / "gem-core"), "mcp", "--profile", profile],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=str(REPO_ROOT),
        env=env,
    )
    try:
        assert proc.stdin is not None and proc.stdout is not None
        out: list[dict] = []
        for req in calls:
            proc.stdin.write(json.dumps(req) + "\n")
            proc.stdin.flush()
            if "id" in req:
                line = proc.stdout.readline()
                out.append(json.loads(line))
        return out
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


class TestTierAIntentAndNegationPolarity:
    def test_explicit_authority_and_negation_stripping(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("ANISGUARD_INTENT_POLARITY", "1")
        parsed = nuance_harvest.parse_prompt_intent_polarity(
            "Only inspect auth_flow.py, do NOT touch billing.py or payments.py",
            repo=tmp_path,
        )
        assert parsed["action_authority"] == "inspect"
        assert parsed["has_explicit_constraints"] is True
        assert "billing.py" in parsed["negated_targets"]
        assert "payments.py" in parsed["negated_targets"]
        assert "billing.py" not in parsed["positive_query"].lower()
        assert "auth_flow.py" in parsed["positive_query"]

        rendered = nuance_harvest.format_explicit_constraints_section(parsed)
        assert "## Explicit Turn Constraints" in rendered
        assert "authority=inspect" in rendered
        assert "billing.py" in rendered

        filtered = nuance_harvest.filter_negated_paths(
            ["src/auth_flow.py", "src/billing.py", "src/payments.py"],
            parsed["negated_targets"],
        )
        assert filtered == ["src/auth_flow.py"]

    def test_toggle_off_disables_intent_polarity_cleanly(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("ANISGUARD_INTENT_POLARITY", "0")
        prompt = "Only inspect auth_flow.py, do NOT touch billing.py"
        parsed = nuance_harvest.parse_prompt_intent_polarity(prompt, repo=tmp_path)
        assert parsed["enabled"] is False
        assert parsed["negated_targets"] == []
        assert parsed["positive_query"] == prompt
        assert nuance_harvest.format_explicit_constraints_section(parsed) == ""

    def test_ordinary_prompt_adds_zero_constraint_bloat(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("ANISGUARD_INTENT_POLARITY", "1")
        parsed = nuance_harvest.parse_prompt_intent_polarity(
            "Fix token parsing bug in adaptive_lod.py", repo=tmp_path
        )
        assert parsed["action_authority"] == "execute"
        assert parsed["has_explicit_constraints"] is False
        assert nuance_harvest.format_explicit_constraints_section(parsed) == ""

    @pytest.mark.parametrize(
        "prompt",
        [
            "I don't think server.py is right",
            "you probably don't see them in the local drive",
            "we dont seek to be statically limiting",
            "I don't really use it, so get rid of the don't bug",
            "never mind, I don't know why ui/app.js is broken",
            "please don't forget it and don't over-engineer this",
            "don't change the way it looks",
        ],
    )
    def test_ordinary_negatives_are_not_do_not_touch_orders(
        self, prompt: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("ANISGUARD_INTENT_POLARITY", "1")
        parsed = nuance_harvest.parse_prompt_intent_polarity(prompt, repo=tmp_path)
        assert parsed["negated_targets"] == []
        assert parsed["positive_query"] == prompt

    @pytest.mark.parametrize(
        ("prompt", "targets"),
        [
            ("don't touch server.py", ["server.py"]),
            ("do not touch billing", ["billing"]),
            (
                "don't change ui/app.js or legacy/utils.py",
                ["ui/app.js", "legacy/utils.py"],
            ),
            ("please do not edit the runtime folder", ["runtime/"]),
            (
                "never modify the `anisguard_contract.py` file",
                ["anisguard_contract.py"],
            ),
            ("fix it but leave auth_legacy alone", ["auth_legacy"]),
            ("ignore vendor/ and avoid parseConfig", ["vendor/", "parseConfig"]),
        ],
    )
    def test_real_do_not_touch_orders_are_kept(
        self,
        prompt: str,
        targets: list[str],
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        monkeypatch.setenv("ANISGUARD_INTENT_POLARITY", "1")
        parsed = nuance_harvest.parse_prompt_intent_polarity(prompt, repo=tmp_path)
        assert parsed["negated_targets"] == targets

    def test_protected_folder_does_not_hide_similarly_named_files(self) -> None:
        paths = ["runtime/gem-core", "scripts/runtime_transaction.ps1"]
        assert nuance_harvest.filter_negated_paths(paths, ["runtime/"]) == [
            "scripts/runtime_transaction.ps1"
        ]

    def test_prepare_native_query_drops_negated_file_when_on(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        (tmp_path / "auth.py").write_text("x = 1\n", encoding="utf-8")
        (tmp_path / "billing.py").write_text("y = 2\n", encoding="utf-8")
        monkeypatch.setenv("ANISGUARD_INTENT_POLARITY", "1")
        q_on = adaptive_lod._prepare_native_query(
            tmp_path, "Inspect auth.py and do not touch billing.py"
        )
        assert "auth.py" in q_on
        assert "billing.py" not in q_on

        monkeypatch.setenv("ANISGUARD_INTENT_POLARITY", "0")
        q_off = adaptive_lod._prepare_native_query(
            tmp_path, "Inspect auth.py and do not touch billing.py"
        )
        assert "billing.py" in q_off


class TestTierACrossLayerPacking:
    def test_cross_layer_prioritizes_external_architectural_areas(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("ANISGUARD_CROSS_LAYER_PACK", "1")
        seeds = ["src/core/ranker.hpp"]
        by_seed = {
            "src/core/ranker.hpp": [
                {"neighbor": "src/core/helper.hpp", "direction": "imports"},
                {"neighbor": "ui/dashboard.js", "direction": "used_by"},
                {"neighbor": "scripts/doctor.py", "direction": "used_by"},
                {"neighbor": "tests/test_ranker.py", "direction": "used_by"},
            ]
        }
        chosen = nuance_harvest.select_cross_layer_neighbors(
            seeds, by_seed, repo=tmp_path, max_items=3
        )
        areas = [row["area"] for row in chosen]
        assert "src/core" not in areas
        assert set(areas) == {"ui", "scripts", "tests"}
        line = nuance_harvest.format_cross_layer_line(chosen)
        assert "[Cross-Layer Coverage]" in line
        assert "ui:ui/dashboard.js" in line

        monkeypatch.setenv("ANISGUARD_CROSS_LAYER_PACK", "0")
        assert (
            nuance_harvest.select_cross_layer_neighbors(seeds, by_seed, repo=tmp_path)
            == []
        )


class TestTierANegativeInvariants:
    def test_surfaces_matching_core_memory_invariant_and_stays_silent_otherwise(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        mem = tmp_path / ".agents" / "memory"
        mem.mkdir(parents=True)
        (mem / "core_memory.md").write_text(
            "# Core Memory\n"
            "- NEVER interpolate raw user strings into `subprocess` with `shell=True`.\n"
            "- [SUPERSEDED] NEVER touch old_cache.py.\n"
            "- Use parameterized SQL queries.\n",
            encoding="utf-8",
        )
        monkeypatch.setenv("ANISGUARD_NEGATIVE_INVARIANTS", "1")
        hit = nuance_harvest.query_negative_invariants_for_prompt(
            tmp_path, "Refactor subprocess runner command execution"
        )
        assert "## Active Repo Invariants" in hit
        assert "shell=True" in hit
        assert "old_cache.py" not in hit

        # Unrelated prompt stays completely silent (zero bloat)
        miss = nuance_harvest.query_negative_invariants_for_prompt(
            tmp_path, "Adjust CSS grid padding in header"
        )
        assert miss == ""

        monkeypatch.setenv("ANISGUARD_NEGATIVE_INVARIANTS", "0")
        assert (
            nuance_harvest.query_negative_invariants_for_prompt(
                tmp_path, "Refactor subprocess runner command execution"
            )
            == ""
        )

    def test_unbackticked_filename_and_v34_json_constraint_rules_match(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        mem = tmp_path / ".agents" / "memory"
        mem.mkdir(parents=True)
        (mem / "core_memory.md").write_text(
            "# Core Memory\n"
            "- NEVER mutate billing.py without updating receipts.py.\n"
            '- [NEGATIVE CONSTRAINT] {"rule": "NEVER disable TLS verification in engine.py", "paths": ["engine.py"], "status": "approved"}\n',
            encoding="utf-8",
        )
        monkeypatch.setenv("ANISGUARD_NEGATIVE_INVARIANTS", "1")
        # Accepts str path as well as Path and matches unbackticked verbatim filenames
        unbackticked = nuance_harvest.query_negative_invariants_for_prompt(
            str(tmp_path), "fix billing.py settlement bug"
        )
        assert "billing.py" in unbackticked and "NEVER mutate" in unbackticked
        # Decodes v3.4 JSON {"rule": ..., "paths": [...]}
        v34_json = nuance_harvest.query_negative_invariants_for_prompt(
            tmp_path, "update TLS config in engine.py"
        )
        assert "TLS" in v34_json and "engine.py" in v34_json
        # Zero false positives on unrelated prompts
        assert (
            nuance_harvest.query_negative_invariants_for_prompt(
                tmp_path, "change css button hover color"
            )
            == ""
        )
        # Tight max_bytes boundary below 140 returns empty cleanly
        assert (
            nuance_harvest.query_negative_invariants_for_prompt(
                tmp_path, "fix billing.py", max_bytes=120
            )
            == ""
        )
        assert (
            nuance_harvest.query_negative_invariants_for_prompt(
                tmp_path, "fix billing.py", enabled=False
            )
            == ""
        )


class TestTierBShadowSequentialPredictor:
    def test_shadow_learns_transitions_tracks_hit_rate_and_respects_toggles(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        for fname in ("schema.sql", "parser.py", "server.ps1", "test_parser.py"):
            (tmp_path / fname).write_text("# stub\n", encoding="utf-8")
        monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
        monkeypatch.setenv("ANISGUARD_SEQUENTIAL_PREDICTOR", "shadow")

        # Simulate recurring workflow chain: schema.sql -> parser.py -> server.ps1
        for _ in range(3):
            nuance_harvest.record_sequential_transition(tmp_path, ["schema.sql"])
            nuance_harvest.record_sequential_transition(tmp_path, ["parser.py"])
            nuance_harvest.record_sequential_transition(tmp_path, ["server.ps1"])

        # Shadow mode returns ZERO prompt bytes while tracking real shadow hits
        block_shadow, info = nuance_harvest.format_sequential_predictions_section(
            tmp_path, ["schema.sql", "parser.py"]
        )
        assert block_shadow == ""
        assert info["mode"] == "shadow"
        assert info["transitions_recorded"] >= 6
        assert info["shadow_trials"] >= 1
        assert info["shadow_hits"] >= 1
        assert info["predictions"][0]["path"] == "server.ps1"

        # Toggle ON emits compact live hint
        monkeypatch.setenv("ANISGUARD_SEQUENTIAL_PREDICTOR", "on")
        block_on, info_on = nuance_harvest.format_sequential_predictions_section(
            tmp_path, ["schema.sql", "parser.py"]
        )
        assert "## Predicted Next Files" in block_on
        assert "server.ps1" in block_on
        assert info_on["mode"] == "on"

        # Toggle OFF emits zero bytes and returns empty predictions
        monkeypatch.setenv("ANISGUARD_SEQUENTIAL_PREDICTOR", "off")
        block_off, info_off = nuance_harvest.format_sequential_predictions_section(
            tmp_path, ["schema.sql", "parser.py"]
        )
        assert block_off == ""
        assert info_off["predictions"] == []

    def test_observer_mode_writes_zero_sequential_state(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        (tmp_path / "a.py").write_text("1\n", encoding="utf-8")
        (tmp_path / "b.py").write_text("2\n", encoding="utf-8")
        monkeypatch.setenv("ANISGUARD_OBSERVER_MODE", "1")
        monkeypatch.setenv("ANISGUARD_SEQUENTIAL_PREDICTOR", "shadow")
        res = nuance_harvest.record_sequential_transition(tmp_path, ["a.py", "b.py"])
        assert res["recorded"] is False
        assert not (
            tmp_path / ".agents" / "working" / "sequential-workflow-v1.json"
        ).exists()


class TestTwoDoorMcpAndSelfTeachingGuides:
    def test_cpp_and_python_discover_include_doors_and_zero_bloat_workflow_guide(
        self,
    ) -> None:
        import mcp_server

        cpp_replies = _call_cpp_mcp(
            "discover",
            [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "pytest", "version": "1.0"},
                    },
                },
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "discover_anisguard_tools",
                        "arguments": {"query": "help", "limit": 5},
                    },
                },
            ],
        )
        listed = cpp_replies[1]["result"]["tools"]
        assert len(listed) == 7
        # Verify ZERO Turn-1 schema bloat: discover tools/list stays compact (<9.5 KB)
        assert len(json.dumps(listed)) < 9500

        cpp_disc = json.loads(cpp_replies[2]["result"]["content"][0]["text"])
        py_disc = json.loads(
            mcp_server._discover_tools_payload({"query": "help", "limit": 5})
        )
        assert cpp_disc["door_counts"] == {
            "agent_rag": 8,
            "background_plumbing": 6,
            "console_admin": 24,
        }
        for payload in (cpp_disc, py_disc):
            assert (
                sum(payload["door_counts"].values()) == payload["total_catalog_tools"]
            )
            assert payload["door_counts"]["agent_rag"] >= 5
            assert "workflow_guide" in payload
            assert "nuance_toggles" in payload["workflow_guide"]
            assert all("door" in row for row in payload["tools"])

    def test_anisguard_console_admin_router_live_help_and_domains(self) -> None:
        plugin_dir = str(REPO_ROOT / "plugins" / "anisguard-antigravity")
        if plugin_dir not in sys.path:
            sys.path.insert(0, plugin_dir)
        import mcp_app_server

        tools = mcp_app_server._tool_definitions()
        names = {t["name"] for t in tools}
        assert "console_admin_router" in names

        help_res = mcp_app_server._call_tool(
            "console_admin_router",
            {"domain": "help", "repo_scope": str(REPO_ROOT)},
        )
        assert help_res["structuredContent"]["status"] == "ok"
        assert "nuance" in help_res["structuredContent"]["help"]["domains"]

        for dom, op in (
            ("nuance", "summary"),
            ("settings", "inspect"),
            ("doctor", "transparency"),
            ("hela", "inspect_lifecycle"),
            ("liaison", "inspect"),
            ("library", "inspect"),
        ):
            res = mcp_app_server._call_tool(
                "console_admin_router",
                {"domain": dom, "operation": op, "repo_scope": str(REPO_ROOT)},
            )
            assert res["structuredContent"]["status"] == "ok"
            assert res["structuredContent"]["domain"] == dom

    def test_console_admin_router_hela_handles_fresh_repo_without_archival(
        self, tmp_path: Path
    ) -> None:
        plugin_dir = str(REPO_ROOT / "plugins" / "anisguard-antigravity")
        if plugin_dir not in sys.path:
            sys.path.insert(0, plugin_dir)
        import mcp_app_server

        (tmp_path / ".agents" / "memory").mkdir(parents=True)
        (tmp_path / ".agents" / "memory" / "core_memory.md").write_text(
            "# Core\n", encoding="utf-8"
        )
        res = mcp_app_server._call_tool(
            "console_admin_router",
            {
                "domain": "hela",
                "operation": "inspect_lifecycle",
                "repo_scope": str(tmp_path),
            },
        )
        assert res["structuredContent"]["status"] == "ok"
        assert res["structuredContent"]["result"]["status"] == "not_initialized"
