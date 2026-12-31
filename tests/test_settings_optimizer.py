from copy import deepcopy

import pytest

from anisguard.platform.settings_optimizer import apply_vscode_optimizations


@pytest.mark.parametrize(
    "profile_kind,disable_indexing,expected_indexing",
    [("ide", True, False), ("ide", False, True), ("antigravity", True, True)],
)
def test_indexing_choice_preserves_owner_advanced_preferences(
    profile_kind, disable_indexing, expected_indexing
):
    original_advanced = {
        "authPermissions": "minimal",
        "workspaceIndexing": "prior owner value",
        "owner.custom": {"enabled": True, "choices": ["preserve", 3]},
    }
    settings = {
        "github.copilot.advanced": deepcopy(original_advanced),
        "owner.unrelated": "preserve",
    }
    prior_object = settings["github.copilot.advanced"]

    result = apply_vscode_optimizations(
        settings,
        config={"cb-wsindex": disable_indexing},
        profile_kind=profile_kind,
    )

    assert result["github.copilot.advanced"] == {
        **original_advanced,
        "workspaceIndexing": expected_indexing,
    }
    assert result["owner.unrelated"] == "preserve"
    assert prior_object == original_advanced


def test_missing_advanced_object_can_receive_the_indexing_choice():
    result = apply_vscode_optimizations({}, config={"cb-wsindex": True})

    assert result["github.copilot.advanced"] == {"workspaceIndexing": False}


@pytest.mark.parametrize("malformed", [None, False, 0, 1.5, "owner text", []])
@pytest.mark.parametrize("profile_kind", ["ide", "antigravity"])
def test_malformed_advanced_object_refuses_without_partial_mutation(
    malformed, profile_kind
):
    settings = {
        "github.copilot.advanced": malformed,
        "github.copilot.editor.enableAutoCompletions": True,
        "search.exclude": {"owner/**": False},
        "owner.unrelated": {"preserve": True},
    }
    before = deepcopy(settings)

    with pytest.raises(
        ValueError, match=r"^github\.copilot\.advanced must be a JSON object$"
    ):
        apply_vscode_optimizations(
            settings,
            config={"cb-manualcompletions": True},
            profile_kind=profile_kind,
        )

    assert settings == before
