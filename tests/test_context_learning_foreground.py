"""Historical proposal lookup uses current wording while retaining raw context."""

import json

from anisguard.controller.context_controller_learning import ControllerLearning


def test_capture_index_and_history_matching_use_foreground_only(tmp_path):
    learning = ControllerLearning(tmp_path)

    def capture(identifier, text, context=None):
        request = {
            "schema_version": 1,
            "repo_scope": str(tmp_path),
            "request_id": identifier,
            "text": text,
            "project_purpose": "Keep the current context accurate.",
            "observations": [],
            "constraints": [],
        }
        if context:
            request["host_context"] = context
        result = {
            "request": request,
            "candidates": [],
            "effective_configuration_ack": {},
            "packet": "isolated capture diagnostic",
            "module_outputs": {},
        }
        return learning.capture(result, "test-conversation", "test-client")

    first = capture("old", "inspect sandstone quarry")
    foreground = "repair orchard drainage"
    raw = foreground + "\n\nRelevant conversation context:\ninspect sandstone quarry"
    second = capture(
        "new",
        raw,
        {
            "current_request": foreground,
            "conversation_context": "inspect sandstone quarry",
        },
    )
    assert first["captured"] and second["captured"]
    index = json.loads((learning.store / "episodes.json").read_text())
    assert index["episodes"][-1]["text"] == foreground
    episode = learning.episode(second["episode_id"])
    assert episode["request"]["text"] == raw
    assert not any(
        row.get("episode_id") == first["episode_id"]
        for row in episode["history_proposals"]
    )
    assert episode["host_use"] == "unknown"
