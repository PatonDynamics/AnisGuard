import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from context_controller_contract import ControllerError, validate_request

REPO = Path(__file__).resolve().parents[1]


def request(**extra):
    return {
        "schema_version": 1,
        "request_id": "host-context-contract",
        "repo_scope": str(REPO),
        "text": "Full immutable wording with all supplied context.",
        "project_purpose": "Keep repository work grounded.",
        **extra,
    }


def test_request_accepts_and_copies_typed_host_context():
    context = {
        "current_request": "Inspect the source file.",
        "conversation_context": "Prior discussion excerpt.",
        "active_task": "T708 implementation",
        "frontier_context": "Root owns task projection integration.",
    }
    caller_value = request(host_context=context)

    validated = validate_request(caller_value)
    context["active_task"] = "mutated after validation"

    assert validated["text"] == caller_value["text"]
    assert validated["host_context"]["active_task"] == "T708 implementation"


@pytest.mark.parametrize(
    "context",
    [
        {"conversation_context": "missing foreground"},
        {"current_request": "Inspect source", "observations": []},
        {"current_request": "Inspect source", "unknown": "reject"},
        {"current_request": 3},
        {"current_request": " "},
        {"current_request": "x" * 12001},
        {"current_request": "Inspect source", "active_task": "x" * 2501},
        {"current_request": "Inspect source", "frontier_context": "bad\x00field"},
    ],
)
def test_request_rejects_invalid_or_unbounded_host_context(context):
    with pytest.raises(ControllerError):
        validate_request(request(host_context=context))


def test_generic_request_without_host_context_remains_compatible():
    value = validate_request(request())

    assert "host_context" not in value
    assert value["observations"] == []


def test_saved_direct_request_context_is_not_rewritten_by_adapter_consistency_rule():
    # Saved/internal requests keep their exact historical text. Equality between
    # foreground and full text is enforced only by the ordinary host adapter.
    value = validate_request(
        request(
            text="Original full wording and appended host context.",
            host_context={"current_request": "Continue from the last point."},
        )
    )

    assert value["text"] == "Original full wording and appended host context."
    assert value["host_context"]["current_request"] == "Continue from the last point."
