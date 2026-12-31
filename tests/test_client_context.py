"""Contract tests for Codex auto-compaction experiment preferences."""

import pytest

from anisguard.platform import client_context


def test_host_default_has_no_number_or_config_snippet():
    report = client_context.build_report()

    assert report["preference"] == {
        "schema_version": 1,
        "mode": "host_default",
        "token_limit": None,
        "scope": "total",
    }
    assert report["config_snippet"] == ""
    assert report["preset_thresholds"] == []
    assert report["repository_applied"] is False
    assert report["client_loaded"] == "not_tested"


def test_custom_threshold_renders_only_documented_codex_keys():
    report = client_context.build_report(
        {
            "mode": "custom_threshold",
            "token_limit": 200000,
            "scope": "body_after_prefix",
        }
    )

    assert report["preference"]["token_limit"] == 200000
    assert report["config_snippet"] == (
        "model_auto_compact_token_limit = 200000\n"
        'model_auto_compact_token_limit_scope = "body_after_prefix"\n'
    )
    assert report["restart_required_after_application"] is True


@pytest.mark.parametrize(
    "value",
    [
        {"mode": "custom_threshold", "token_limit": True},
        {"mode": "custom_threshold", "token_limit": 0},
        {"mode": "custom_threshold", "token_limit": 10000001},
        {"mode": "unknown"},
        {"mode": "host_default", "token_limit": 1000},
        {"scope": "unknown"},
    ],
)
def test_invalid_preferences_fail_closed(value):
    with pytest.raises(client_context.ClientContextError):
        client_context.normalize_preference(value)
