"""Context use and limits for every client, from the records they really write."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from anisguard.core import model_context as mc
from anisguard.core import token_budget

# One reply as each client records it, with the context it occupied.
CODEX = [
    {"type": "turn_context", "payload": {"model": "gpt-6.2-sol"}},
    {
        "type": "event_msg",
        "payload": {
            "type": "token_count",
            "info": {
                "total_token_usage": {"total_tokens": 12_194_529},
                "last_token_usage": {
                    "input_tokens": 177_085,
                    "cached_input_tokens": 176_188,
                    "output_tokens": 425,
                    "total_tokens": 177_510,
                },
                "model_context_window": 475_000,
            },
        },
    },
]
ANTIGRAVITY = [
    {
        "step_index": 8,
        "source": "MODEL",
        "model": "gemini-4-neon-xhigh",
        "input_tokens": 14_167,
        "cache_read_tokens": 29_989,
        "output_tokens": 1_273,
        "tool_calls": [{"name": "x", "args": {"output_tokens": 999_999}}],
    },
    {"step_index": 9, "type": "TOOL_OUTPUT", "content": "x" * 300_000},
]
CLAUDE = [
    {
        "type": "assistant",
        "message": {
            "model": "claude-opus-5-6",
            "usage": {
                "input_tokens": 2,
                "cache_creation_input_tokens": 22_401,
                "cache_read_input_tokens": 425_454,
                "output_tokens": 6_637,
            },
        },
    },
    {
        "type": "assistant",
        "isSidechain": True,
        "message": {"model": "claude-haiku-5-5", "usage": {"input_tokens": 9}},
    },
    {"type": "user", "toolUseResult": {"usage": {"input_tokens": 5}}},
]
OLLAMA = [
    {
        "model": "llama3.3:70b",
        "message": {"role": "assistant", "content": "hello"},
        "done": True,
        "prompt_eval_count": 31_000,
        "eval_count": 500,
    }
]
HOMEMADE = [
    {
        "model": "deepseek-ai/deepseek-flash",
        "usage": {
            "prompt_tokens": 50_000,
            "completion_tokens": 1_000,
            "total_tokens": 51_000,
            "prompt_cache_hit_tokens": 40_000,
        },
    }
]


def log(path: Path, records: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(record) for record in records) + "\n")
    return path


@pytest.mark.parametrize(
    "records, used, window, model, client",
    [
        (CODEX, 177_510, 475_000, "gpt-6.2-sol", "codex"),
        (ANTIGRAVITY, 45_429, None, "gemini-4-neon-xhigh", "antigravity"),
        (CLAUDE, 454_494, None, "claude-opus-5-6", "claude"),
        (HOMEMADE, 51_000, None, "deepseek-ai/deepseek-flash", "generic"),
        (OLLAMA, 31_500, None, "llama3.3:70b", "ollama"),
    ],
    ids=["codex", "antigravity", "claude", "homemade", "ollama"],
)
def test_each_client_log_gives_an_exact_reading(
    tmp_path, records, used, window, model, client
):
    path = log(tmp_path / "log.jsonl", records)
    assert mc.read_transcript(path) == mc.ContextReading(used, window, model, client)


@pytest.mark.parametrize(
    "usage, tokens",
    [
        (
            {
                "promptTokenCount": 10,
                "candidatesTokenCount": 5,
                "thoughtsTokenCount": 2,
            },
            17,
        ),
        ({"promptTokenCount": 10, "totalTokenCount": 40}, 40),
        ({"prompt_eval_count": 7, "eval_count": 3}, 10),
        ({"input_tokens": True, "output_tokens": -4}, None),
        ({}, None),
        ("12", None),
    ],
)
def test_other_usage_shapes(usage, tokens):
    assert mc.usage_tokens(usage) == tokens


def test_reading_survives_partial_lines_and_ignores_history_before_compaction(tmp_path):
    path = log(tmp_path / "log.jsonl", CLAUDE)
    baseline = path.stat().st_size
    with open(path, "a") as stream:
        stream.write('{"type":"assistant","message":{"usage":{"input_tok')
    assert mc.read_transcript(path).used == 454_494
    assert mc.read_transcript(path, baseline_bytes=baseline) is None
    assert mc.read_transcript(tmp_path / "absent.jsonl") is None


def test_a_reply_behind_large_tool_output_is_still_found(tmp_path):
    filler = [{"type": "tool", "content": "y" * 700_000} for _ in range(3)]
    path = log(tmp_path / "log.jsonl", [*HOMEMADE, *filler])
    assert mc.read_transcript(path).used == 51_000


@pytest.mark.parametrize(
    "name, family",
    [
        ("deepseek-ai/DeepSeek-V4-Pro-0813", "deepseek-v4"),
        ("deepseek-flash", "deepseek-flash"),
        ("us.anthropic.claude-sonnet-5-6", "claude-sonnet-5"),
        ("claude-opus-4-8[1m]", "claude-opus-4-8"),
        ("claude-3.7-sonnet", "claude-3-7"),
        ("claude-something-new", "claude"),
        ("Qwen/Qwen3.5-35B-A3B-FP8", "qwen"),
        ("meta-llama/llama-3-o3-tuned:free", "llama"),
    ],
)
def test_the_most_specific_family_wins(name, family):
    window = mc.MODEL_CONTEXT_WINDOWS[family]
    assert mc.known_window(name) == (window, f"model_table:{family}")


def test_limits_are_learned_from_clients_and_the_owner_has_the_last_word():
    assert mc.known_window("brand-new-1", "generic") is None
    assert mc.learn_window("Lab/Brand-New-1", "codex", 475_000)
    assert not mc.learn_window("lab/brand-new-1", "codex", 475_000)
    assert mc.known_window("brand-new-1", "generic") == (
        475_000,
        "learned:codex/brand-new-1",
    )
    # A client's own limit comes first; otherwise the smaller one is safer.
    mc.learn_window("brand-new-1", "claude", 200_000)
    assert mc.known_window("brand-new-1", "codex")[0] == 475_000
    assert mc.known_window("brand-new-1", "generic")[0] == 200_000
    path = mc.registry_path()
    data = json.loads(path.read_text())
    data["owner"] = {"brand-new": 131_072, "broken": "many"}
    path.write_text(json.dumps(data))
    assert mc.known_window("brand-new-1", "codex") == (131_072, "owner:brand-new")
    assert path.stat().st_mode & 0o077 == 0


@pytest.mark.parametrize("window", [None, True, 0, 100, 10**12])
def test_implausible_limits_are_not_learned(window):
    assert not mc.learn_window("model", "codex", window)


def budget(repo: Path, **payload) -> dict:
    return token_budget.evaluate_and_record_token_budget(
        repo, session_id="s", event_name="PostToolUse", payload=payload
    )


def test_a_session_adapts_when_the_model_changes(tmp_path):
    path = log(tmp_path / "log.jsonl", HOMEMADE)
    first = budget(tmp_path, transcript_path=str(path))
    assert (first["window_tokens"], first["measured"]) == (1_000_000, True)
    local = {"model": "llama-local", "usage": {"prompt_tokens": 90_000}}
    log(path, [*HOMEMADE, local])
    second = budget(tmp_path, transcript_path=str(path))
    assert (second["model"], second["used_tokens"]) == ("llama-local", 90_000)
    assert second["window_tokens"] == 128_000 and second["zone"] == "soft_flush"


def test_a_limit_reported_for_one_model_is_not_given_to_the_next(tmp_path):
    first = budget(
        tmp_path, model="big", context_tokens=9, model_context_window=475_000
    )
    assert first["window_tokens"] == 475_000
    # The same model keeps the limit it reported, even when an event omits it.
    assert budget(tmp_path, context_tokens=9)["window_tokens"] == 475_000
    second = budget(tmp_path, model="llama-local", context_tokens=90_000)
    assert second["window_tokens"] == 128_000
    assert mc.known_window("llama-local") == (128_000, "model_table:llama")


def test_the_owner_limit_beats_the_one_a_client_reports(tmp_path):
    path = mc.registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"owner": {"my-model": 128_000}}))
    entry = budget(
        tmp_path, model="my-model", context_tokens=90_000, model_context_window=10**6
    )
    assert entry["window_tokens"] == 128_000 and entry["zone"] == "soft_flush"
    assert entry["window_source"] == "owner:my-model" and entry["measured"]


def test_only_a_measured_reading_uses_up_the_automatic_save(tmp_path):
    guess = budget(tmp_path, model="mystery", context_tokens=120_000)
    assert guess["zone"] == "auto_compact_ready" and not guess["measured"]
    assert not guess["trigger_soft_flush"] and not guess["trigger_auto_compact"]
    exact = budget(
        tmp_path, model="mystery", context_tokens=120_000, model_context_window=128_000
    )
    assert exact["trigger_auto_compact"] and exact["compact_flushed"]
    # A compaction that really happens counts, whatever the reading was.
    real = token_budget.evaluate_and_record_token_budget(
        tmp_path / "b", session_id="s", event_name="PreCompact", payload={}
    )
    assert real["compact_flushed"] and real["compaction_phase"] == "host_precompact"


def test_an_unwritable_limit_file_does_not_count_an_event_twice(tmp_path, monkeypatch):
    def refuse(*_):
        raise PermissionError("read-only home")

    monkeypatch.setattr(mc, "learn_window", refuse)
    reading = {"model": "m", "context_tokens": 28_000, "model_context_window": 32_768}
    first = budget(tmp_path, **reading)
    assert first["trigger_auto_compact"] and first["tool_calls"] == 1
    assert budget(tmp_path, **reading)["tool_calls"] == 2


def test_limits_belong_to_the_selected_anisguard_home(tmp_path, monkeypatch):
    monkeypatch.delenv("ANISGUARD_MODEL_WINDOWS_PATH", raising=False)
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(tmp_path))
    assert mc.registry_path() == (
        tmp_path / ".anisguard/learning/model-windows-v1.json"
    )


def test_a_homemade_client_can_simply_report_its_state(tmp_path):
    entry = budget(
        tmp_path, model="my-model", context_tokens=20_000, model_context_window=32_768
    )
    assert entry["measured"] and entry["window_source"] == "host_reported"
    assert mc.known_window("my-model") == (32_768, "learned:unknown/my-model")


def test_an_unknown_model_is_marked_as_not_measured(tmp_path):
    entry = budget(tmp_path, model="mystery", context_tokens=120_000)
    assert entry["window_source"] == "default_fallback" and not entry["measured"]
    assert not budget(tmp_path / "other", model="deepseek-flash")["measured"]


def test_read_only_sessions_teach_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("ANISGUARD_OBSERVER_MODE", "1")
    budget(tmp_path, model="m", context_tokens=9_000, model_context_window=32_768)
    assert not mc.registry_path().exists()
