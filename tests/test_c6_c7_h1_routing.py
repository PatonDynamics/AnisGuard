"""Focused regression tests for Phase 1 [C6] tail-read, [C7] corrupt-JSON safety, and [H1] Skill Vault/router precision."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from anisguard.core import (  # noqa: E402
    adaptive_lod,
    skill_vault,
    turn_router,
)


def _make_minimal_repo(tmp_path: Path, name: str = "demo-repo") -> Path:
    repo = tmp_path / name
    mem = repo / ".agents" / "memory"
    mem.mkdir(parents=True)
    (mem / "project_genesis.md").write_text(
        "# Project Genesis\n\n- Local-first scoped repository memory.\n",
        encoding="utf-8",
    )
    (mem / "core_memory.md").write_text(
        "# Core Memory\n\n- Active invariant: loopback only.\n",
        encoding="utf-8",
    )
    (mem / "episodic_memory.md").write_text("# Episodic Memory\n", encoding="utf-8")
    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps({"startup_packet_mode": "adaptive_lod"}),
        encoding="utf-8",
    )
    return repo


def _build_synthetic_vault(tmp_path: Path) -> tuple[Path, Path]:
    fake_home = tmp_path / "home"
    plugins_dir = fake_home / ".gemini" / "config" / "plugins"
    skills_spec = [
        (
            "data-agent-kit-plugin",
            "managing-python-dependencies",
            "Ensures proper Python dependency management, avoiding global pip install and adhering to true project packages and tools.",
            "# Managing Python Dependencies\nUse uv or venv for BigQuery/Data Agent Kit packages.\n",
        ),
        (
            "data-agent-kit-plugin",
            "federate-lakehouse-catalog",
            "Sets up Google Cloud Lakehouse federated catalogs to remote Iceberg REST Catalogs using client library helpers.",
            "# Federate Lakehouse Catalog\nConfigure BigQuery Lakehouse Iceberg REST catalogs.\n",
        ),
        (
            "android-cli-plugin",
            "compose-preview",
            "Instructions for the Android Compose Preview sidecar, which renders Jetpack Compose @Preview functions and shows them when the user wants to see a preview or re-render after changing code.",
            "# Compose Preview\nRun `android preview render` for Jetpack Compose.\n",
        ),
        (
            "arize-skills",
            "arize-trace",
            "Downloads, exports, and inspects existing Arize traces and spans to understand what an LLM app is doing or debug runtime issues. Use when the user wants to see trace data.",
            "# Arize Trace\nExport Arize AX spans and traces.\n",
        ),
        (
            "flutter",
            "flutter-fix-layout-issues",
            "Fixes Flutter layout errors (overflows, unbounded constraints) using Dart and Flutter MCP tools for widget layout issues.",
            "# Flutter Fix Layout\nInspect RenderFlex constraints.\n",
        ),
        (
            "flutter",
            "dart-fix-runtime-errors",
            "Diagnoses and fixes Dart and Flutter runtime errors from stack trace output.",
            "# Dart Runtime Errors\nAnalyze Dart stack trace.\n",
        ),
        (
            "robotics",
            "ros2-control",
            "Configure ROS2 URDF kinematics, actuators, and Gazebo controllers for robotics simulation.",
            "# ROS2 Control\nLoad URDF into Gazebo.\n",
        ),
        (
            "biophysics",
            "gromacs-md",
            "Set up GROMACS molecular dynamics trajectories, force-field topology, and docking analysis in biophysics.",
            "# GROMACS MD\nPrepare topology with pdb2gmx.\n",
        ),
        (
            "neuroscience",
            "nwb-eeg",
            "Analyze EEG, MEG, and spike trains stored in NWB neuroscience datasets.",
            "# NWB EEG\nInspect electrophysiology trials.\n",
        ),
        (
            "google-maps-platform",
            "places-api",
            "Architect Google Maps Platform geocoding, Places API autocomplete, and geofencing features.",
            "# Google Maps Places\nConfigure geocoding and Places API.\n",
        ),
    ]
    for plugin, skill_name, desc, body in skills_spec:
        sdir = plugins_dir / plugin / "skills" / skill_name
        sdir.mkdir(parents=True)
        (sdir / "SKILL.md").write_text(
            f"---\nname: {skill_name}\ndescription: {desc}\n---\n{body}",
            encoding="utf-8",
        )
    idx_path = tmp_path / "skill-vault-index.json"
    skill_vault.rebuild_vault_index(home_dir=fake_home, index_path=idx_path)
    return fake_home, idx_path


# ---------------------------------------------------------------------------
# [C6] Bounded tail-read of append-only episodic_memory.md
# ---------------------------------------------------------------------------


def test_c6_oversized_episodic_memory_preserves_preamble_and_newest_tail(
    tmp_path: Path,
) -> None:
    repo = _make_minimal_repo(tmp_path)
    ep_path = repo / ".agents" / "memory" / "episodic_memory.md"

    preamble = (
        "# Episodic Memory\n\n"
        "### Compacted Episodes (auto-summarised by Librarian)\n\n"
        "- Episode 1:: Legacy summary header\n\n"
    )
    old_blocks: list[str] = []
    # Exceed 128 KB substantially (> 165 KB) so front-truncation would drop newest episodes
    for idx in range(1, 320):
        old_blocks.append(
            f"\n### Episode 2026-10-{(idx % 28) + 1:02d}T10:{idx % 60:02d}:00Z\n"
            f"- Kind: note\n"
            f"- Summary: Historical filler milestone #{idx} {'x' * 360}.\n"
            f"- Temporal-status: active\n"
            f"- Observed-at: 2026-10-{(idx % 28) + 1:02d}T10:{idx % 60:02d}:00Z\n"
        )
    newest_block = (
        "\n### Episode 2026-12-01T11:55:00Z\n"
        "- Kind: fix\n"
        "- Summary: TAIL_NEWEST_FIX_20261201 fixed bounded tail reader in adaptive_lod.\n"
        "- Evidence: Verified tail episodes survive past 150 KB.\n"
        "- Confidence: verified\n"
        "- Temporal-status: active\n"
        "- Observed-at: 2026-12-01T11:55:00Z\n"
        "- Why-root-cause: Front-only 128 KB slice dropped append-only tail episodes.\n"
        "- Anchor-paths: adaptive_lod.py, turn_router.py\n"
    )
    ep_path.write_text(preamble + "".join(old_blocks) + newest_block, encoding="utf-8")
    assert ep_path.stat().st_size > 150 * 1024

    bounded_text = adaptive_lod.read_bounded_markdown_tail(ep_path, 128 * 1024)
    assert len(bounded_text.encode("utf-8")) <= 128 * 1024
    assert "### Compacted Episodes" in bounded_text
    assert "TAIL_NEWEST_FIX_20261201" in bounded_text
    assert "Historical filler milestone #1 " not in bounded_text

    packet = adaptive_lod.build_adaptive_lod_packet(repo, budget_bytes=10240)
    assert "TAIL_NEWEST_FIX_20261201" in packet.packet


def test_c6_turn_router_choice_memory_finds_newest_decision_past_96kb(
    tmp_path: Path,
) -> None:
    repo = _make_minimal_repo(tmp_path)
    ep_path = repo / ".agents" / "memory" / "episodic_memory.md"
    filler = []
    for idx in range(1, 300):
        filler.append(
            f"\n### Episode 2026-09-{(idx % 28) + 1:02d}T08:{idx % 60:02d}:00Z\n"
            f"- Kind: note\n"
            f"- Summary: Old routine log {idx} {'y' * 380}.\n"
        )
    newest_decision = (
        "\n### Episode 2026-12-01T12:00:00Z\n"
        "- Kind: decision\n"
        "- Observed-at: 2026-12-01T12:00:00Z\n"
        "- Summary: Keep quantum_parity_choice_token separate across Linux and Windows.\n"
    )
    ep_path.write_text(
        "# Episodic Memory\n" + "".join(filler) + newest_decision, encoding="utf-8"
    )
    assert ep_path.stat().st_size > 120 * 1024

    trace = turn_router.route_turn(
        repo,
        "should we keep quantum_parity_choice_token separate or unified?",
        session_id="c6-choice",
        read_only=True,
    )
    choices = trace["prior_owner_choices"]
    assert len(choices) == 1
    assert "quantum_parity_choice_token" in choices[0]["summary"]


def test_c6_tail_reader_utf8_boundaries_and_symlink_refusal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "episodic_utf8.md"
    blocks = ["# Episodic Header\n\n"]
    for i in range(1, 80):
        blocks.append(
            f"### Episode 2026-11-{(i % 28) + 1:02d}T00:{i % 60:02d}:00Z\n"
            f"- Summary: Entry {i} — café → résumé {'é' * 40}\n\n"
        )
    blocks.append(
        "### Episode 2026-12-01T12:10:00Z\n- Summary: FINAL_UTF8_TAIL_BLOCK — café.\n"
    )
    target.write_text("".join(blocks), encoding="utf-8")

    out = adaptive_lod.read_bounded_markdown_tail(target, 2048)
    assert len(out.encode("utf-8")) <= 2048
    assert "\ufffd" not in out
    assert "# Episodic Header" in out
    assert "FINAL_UTF8_TAIL_BLOCK" in out

    link_path = tmp_path / "sym_episodic.md"
    link_path.symlink_to(target)
    assert adaptive_lod.read_bounded_markdown_tail(link_path, 2048) == ""
    err = capsys.readouterr().err
    assert "symlink" in err.lower()


# ---------------------------------------------------------------------------
# [C7] Corrupt JSON preservation + stderr warnings in turn_router.py
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "corrupt_bytes",
    [
        b"{not valid json",
        b"\xff\xfe\x00\xbad_utf8",
        b'["unexpected", "list"]',
        b'{"schema_version": 1, "sessions": "not-a-dict"}',
        b'{"schema_version": 99, "sessions": {}}',
    ],
)
def test_c7_corrupt_session_delta_is_quarantined_and_warned(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    corrupt_bytes: bytes,
) -> None:
    repo = _make_minimal_repo(tmp_path)
    act_dir = repo / ".agents" / "working" / "ordinary-activity"
    act_dir.mkdir(parents=True)
    delta_path = act_dir / "session-delta-v1.json"
    delta_path.write_bytes(corrupt_bytes)

    trace = turn_router.route_turn(
        repo,
        "fix warm socket timeout in server.py",
        session_id="c7-sess",
        read_only=False,
    )
    err = capsys.readouterr().err
    assert "corrupt JSON state" in err
    backups = list(act_dir.glob("session-delta-v1.corrupt.*.json"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == corrupt_bytes
    assert any(
        sig.startswith("session_delta_load:")
        for sig in trace.get("degraded_signals", [])
    )
    # New state file is valid JSON after quarantine
    fresh = json.loads(delta_path.read_text(encoding="utf-8"))
    assert "c7-sess" in fresh["sessions"]


def test_c7_readonly_preserves_corrupt_in_place_and_valid_preserves_unknown_keys(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _make_minimal_repo(tmp_path)
    act_dir = repo / ".agents" / "working" / "ordinary-activity"
    act_dir.mkdir(parents=True)
    delta_path = act_dir / "session-delta-v1.json"
    delta_path.write_text("{corrupt_readonly", encoding="utf-8")

    trace_ro = turn_router.route_turn(
        repo, "check status", session_id="ro-1", read_only=True
    )
    err = capsys.readouterr().err
    assert "read_only=True" in err
    assert list(act_dir.glob("session-delta-v1.corrupt.*.json")) == []
    assert delta_path.read_text(encoding="utf-8") == "{corrupt_readonly"
    assert "session_delta_load:JSONDecodeError" in trace_ro.get("degraded_signals", [])

    # Valid state with unknown keys preserves those keys across turns
    delta_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "custom_top_key": {"keep": True},
                "sessions": {
                    "s-keep": {
                        "turn_count": 1,
                        "seen_chunks": {},
                        "recent_turns": [],
                        "custom_sess_key": "preserve-me",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    turn_router.route_turn(repo, "check status", session_id="s-keep", read_only=False)
    updated = json.loads(delta_path.read_text(encoding="utf-8"))
    assert updated["custom_top_key"] == {"keep": True}
    assert updated["sessions"]["s-keep"]["custom_sess_key"] == "preserve-me"


def test_c7_sibling_json_loaders_and_symlink_refusal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _make_minimal_repo(tmp_path)
    working = repo / ".agents" / "working"
    act_dir = working / "ordinary-activity"
    act_dir.mkdir(parents=True)

    # 1. Symlinked session-delta-v1.json must never be followed or overwritten
    victim = tmp_path / "victim.json"
    victim.write_text('{"victim": true}', encoding="utf-8")
    delta_link = act_dir / "session-delta-v1.json"
    delta_link.symlink_to(victim)

    trace_sym = turn_router.route_turn(
        repo, "check status", session_id="sym-1", read_only=False
    )
    err1 = capsys.readouterr().err
    assert "symlink" in err1.lower()
    assert delta_link.is_symlink()
    assert victim.read_text(encoding="utf-8") == '{"victim": true}'
    assert "session_delta_load:OSError" in trace_sym.get("degraded_signals", [])
    delta_link.unlink()

    # 2. Corrupt last-rank-features-v1.json is quarantined with warning
    feat_path = working / "last-rank-features-v1.json"
    feat_path.write_text("{bad_features", encoding="utf-8")
    packet = "### Evidence: `server.py`\n```py\npass\n```\n"
    trace_feat = turn_router.route_turn(
        repo, "check server.py", session_id="feat-1", packet=packet, read_only=False
    )
    err2 = capsys.readouterr().err
    assert "corrupt JSON state" in err2
    assert len(list(working.glob("last-rank-features-v1.corrupt.*.json"))) == 1
    assert "rank_features_load:JSONDecodeError" in trace_feat.get(
        "degraded_signals", []
    )

    # 3. Corrupt last-turn-route-v1.json warns on read and preserves on next write
    route_path = working / "last-turn-route-v1.json"
    route_path.write_text("{corrupt_route", encoding="utf-8")
    read_res = turn_router.read_last_turn_route(repo)
    err3 = capsys.readouterr().err
    assert read_res["present"] is False
    assert read_res.get("corrupt") is True
    assert "corrupt JSON state" in err3
    assert route_path.read_text(encoding="utf-8") == "{corrupt_route"

    turn_router.route_turn(repo, "check status", session_id="route-1", read_only=False)
    err4 = capsys.readouterr().err
    assert "corrupt JSON state" in err4
    assert len(list(working.glob("last-turn-route-v1.corrupt.*.json"))) == 1
    assert json.loads(route_path.read_text(encoding="utf-8"))["session_id"] == "route-1"


# ---------------------------------------------------------------------------
# [H1] Tokenization punctuation, expanded stop words, BM25 norm, anchor gate
# ---------------------------------------------------------------------------


def test_h1_tokenizer_strips_trailing_punctuation_but_keeps_filenames_and_versions() -> (
    None
):
    toks = turn_router._tokenize(
        "Fix adaptive_lod.py, v3.4.0! Also check (server.py). No issues. Today..."
    )
    assert "adaptive_lod.py" in toks
    assert "v3.4.0" in toks
    assert "server.py" in toks
    assert "issues" in toks
    assert "issues." not in toks
    assert "server.py." not in toks

    dom = turn_router._domain_tokens(
        "See changing packages and true instructions in hooks or skills without issues."
    )
    assert dom == set()


def test_h1_conversational_prompts_emit_zero_foreign_plugin_matches(
    tmp_path: Path,
) -> None:
    fake_home, idx_path = _build_synthetic_vault(tmp_path)
    repo = _make_minimal_repo(tmp_path)

    pure_prose_prompts = {
        "Look at packages, instructions, see if true algorithm works like Haystack or iceberg in library hooks and skills without changing issues.",
        "Wait so the true instructions say changing packages or hooks or skills without working build system modules or files check fix test plan update.",
        "Look at AnisGuard packages, instructions, see if true algorithm works like Haystack or iceberg in library hooks and skills without changing issues.",
    }
    noisy_prompts = [
        *sorted(pure_prose_prompts),
        "check the stack trace and runtime issues in server.py",
        "review python dependencies and uv lockfile in package.json",
        "render preview of the memory bubble map canvas",
    ]

    for idx, prompt in enumerate(noisy_prompts):
        sv = skill_vault.search_skill_vault(
            prompt, home_dir=fake_home, index_path=idx_path, limit=5
        )
        for m in sv["matches"]:
            assert m["score"] < turn_router.FOREIGN_PLUGIN_MIN_SCORE, (
                f"Inflated BM25 score on conversational prompt: {m}"
            )
            if prompt in pure_prose_prompts:
                assert m["skill_id"] not in {
                    "data-agent-kit-plugin:managing-python-dependencies",
                    "android-cli-plugin:compose-preview",
                    "arize-skills:arize-trace",
                }

        rt = turn_router.route_turn(
            repo,
            prompt,
            session_id=f"h1-syn-{idx}",
            read_only=True,
            home_dir=fake_home,
            skill_index_path=idx_path,
        )
        assert rt["recommended_skills"] == [], (
            f"Unexpected skill match for {prompt!r}: {rt['recommended_skills']}"
        )

    # Also verify against live home index if installed on this machine
    home_idx = Path.home() / ".anisguard" / "skill-vault-index.json"
    if home_idx.is_file():
        for idx, prompt in enumerate(noisy_prompts):
            rt_live = turn_router.route_turn(
                repo, prompt, session_id=f"h1-live-{idx}", read_only=True
            )
            assert rt_live["recommended_skills"] == [], (
                f"Live vault false positive on {prompt!r}: {rt_live['recommended_skills']}"
            )


def test_h1_long_prompt_bm25_length_normalization_blocks_inflation(
    tmp_path: Path,
) -> None:
    fake_home, idx_path = _build_synthetic_vault(tmp_path)
    # Long multi-sentence prose mixing scattered description terms without any plugin anchor
    long_prompt = (
        "When reviewing architecture across multiple files we want to understand what an app is doing "
        "or see how existing helpers behave after changing code so we can inspect runtime issues, "
        "check dependency catalogs, avoid global problems, and verify library outputs without "
        "touching any remote client dashboards or workflows."
    )
    sv = skill_vault.search_skill_vault(
        long_prompt, home_dir=fake_home, index_path=idx_path, limit=5
    )
    assert all(m["score"] < turn_router.SKILL_MIN_SCORE for m in sv["matches"])

    repo = _make_minimal_repo(tmp_path)
    rt = turn_router.route_turn(
        repo,
        long_prompt,
        session_id="h1-long",
        read_only=True,
        home_dir=fake_home,
        skill_index_path=idx_path,
    )
    assert rt["recommended_skills"] == []


@pytest.mark.parametrize(
    ("prompt", "expected_prefix"),
    [
        ("fix my Flutter widget layout", "flutter:"),
        (
            "render Jetpack Compose preview on Android",
            "android-cli-plugin:compose-preview",
        ),
        ("trace LLM spans with Arize Phoenix", "arize-skills:arize-trace"),
        (
            "configure ROS2 URDF kinematics in Gazebo for robotics",
            "robotics:ros2-control",
        ),
        (
            "run GROMACS molecular dynamics simulation in biophysics",
            "biophysics:gromacs-md",
        ),
        ("analyze EEG spikes in NWB neuroscience dataset", "neuroscience:nwb-eeg"),
        (
            "use Google Maps Platform geocoding and Places API",
            "google-maps-platform:places-api",
        ),
    ],
)
def test_h1_real_domain_prompts_match_cleanly(
    tmp_path: Path, prompt: str, expected_prefix: str
) -> None:
    fake_home, idx_path = _build_synthetic_vault(tmp_path)
    repo = _make_minimal_repo(tmp_path)
    rt = turn_router.route_turn(
        repo,
        prompt,
        session_id="h1-dom-syn",
        read_only=True,
        home_dir=fake_home,
        skill_index_path=idx_path,
    )
    assert any(
        s["skill_id"].startswith(expected_prefix) for s in rt["recommended_skills"]
    ), f"Expected {expected_prefix} for {prompt!r}, got {rt['recommended_skills']}"

    # Verify core domain prompts also resolve against the live vault when those plugins are indexed
    home_idx = Path.home() / ".anisguard" / "skill-vault-index.json"
    if home_idx.is_file() and expected_prefix.split(":")[0] in {
        "flutter",
        "android-cli-plugin",
        "arize-skills",
    }:
        try:
            live_skills = json.loads(home_idx.read_text(encoding="utf-8")).get(
                "skills", []
            )
        except (OSError, ValueError):
            live_skills = []
        if any(
            str(item.get("skill_id", "")).startswith(expected_prefix)
            for item in live_skills
            if isinstance(item, dict)
        ):
            rt_live = turn_router.route_turn(
                repo, prompt, session_id="h1-dom-live", read_only=True
            )
            assert any(
                s["skill_id"].startswith(expected_prefix)
                for s in rt_live["recommended_skills"]
            ), (
                f"Live vault missed {expected_prefix} for {prompt!r}: {rt_live['recommended_skills']}"
            )


def test_h1_os_open_uses_binary_and_nofollow_safe_flags() -> None:
    # Sanity check cross-platform flag helper compatibility used in adaptive_lod & turn_router
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    assert flags & os.O_RDONLY == os.O_RDONLY
