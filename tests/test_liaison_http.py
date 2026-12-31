"""Real HTTP boundaries for local liaison inspection and explicit UI sampling."""

import json
import urllib.error
import urllib.parse
import urllib.request

from tests import test_deployment_http as http_fixtures

backend = http_fixtures.backend


def _request(backend, path, body=None, token=True):
    _, url, auth, _, _, _ = backend
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-AnisGuard-Token"] = auth
    request = urllib.request.Request(
        url + path,
        data=None if body is None else json.dumps(body).encode(),
        headers=headers,
    )
    try:
        response = urllib.request.urlopen(request, timeout=15)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        return response.status, json.load(response)


def test_liaison_inspection_is_read_only_and_does_not_claim_client_loading(backend):
    platform, _, _, _, repo, _ = backend
    before = {
        str(p.relative_to(repo)): p.read_bytes() for p in repo.rglob("*") if p.is_file()
    }
    status, result = _request(
        backend, "/api/liaison?dir=" + urllib.parse.quote(str(repo))
    )
    if platform == "powershell":
        assert status == 501
        assert result["backend_state"] == "unavailable_on_powershell_backend"
        assert result["client_loaded"] is False
    else:
        assert status == 200, result
        inspection = result["inspection"]
        assert inspection["repo_scope"] == str(repo.resolve())
        assert inspection["state"] == "inactive"
        assert inspection["tasks"] == []
        assert inspection["is_memory_tier"] is False
        assert result["backend_states"]["read_only"] is True
        assert result["backend_states"]["client_loaded"] is False
    assert not (repo / ".agents/working/liaison-v1.json").exists()
    assert not (repo / ".agents/working/liaison-v1.lock").exists()
    assert before == {
        str(p.relative_to(repo)): p.read_bytes() for p in repo.rglob("*") if p.is_file()
    }


def test_liaison_status_has_no_http_mutation_route(backend):
    status, _ = _request(backend, "/api/liaison", {"action": "start"}, token=False)
    assert status == 403
    status, result = _request(backend, "/api/liaison", {"action": "start"})
    assert status == 405, result


def test_ui_sample_uses_labeled_saved_continuity_cap_and_refuses_invalid_saved_cap(
    backend,
):
    platform, _, _, _, repo, state = backend
    config = state / "config.json"
    config.write_text(
        json.dumps({"slider-context": "0", "continuity-packet-bytes": "8192"})
    )
    root = state.parent / ".codex/sessions/2026/10/06"
    root.mkdir(parents=True)
    source = root / "rollout-ui-budget.jsonl"
    source.write_text(
        json.dumps(
            {"type": "session_meta", "payload": {"id": "ui-budget", "cwd": str(repo)}}
        )
        + "\n"
        + json.dumps(
            {
                "timestamp": "2026-10-06T00:00:00Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": "The corrected continuity decision is scoped.",
                        }
                    ],
                },
            }
        )
        + "\n"
    )
    before = source.read_bytes()
    status, result = _request(
        backend,
        "/api/conversation-context/sample",
        {"repo_scope": str(repo), "query": "continuity decision"},
    )
    if platform == "powershell":
        assert status == 501
        return
    assert status == 200, result
    preference = result["sampling_preferences"]
    assert preference["continuity_packet_max_bytes"] == 8192
    assert preference["continuity_source"] == "explicit"
    assert preference["scope"] == "saved_choice_for_explicit_ui_sample"
    assert preference["query_selection_observed"] is False
    assert preference["native_applied_state_observed"] is False
    assert result["selection_policy"]["maximum_packet_bytes"] == 8192
    assert source.read_bytes() == before
    config.write_text('{"continuity-packet-bytes":null}')
    status, result = _request(
        backend,
        "/api/conversation-context/sample",
        {"repo_scope": str(repo), "query": "continuity decision"},
    )
    assert status == 400
    assert "continuity-packet-bytes" in result["error"]
    assert source.read_bytes() == before
