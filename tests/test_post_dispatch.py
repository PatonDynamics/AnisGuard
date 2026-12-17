"""POST transport and route contracts without invoking mutable endpoints."""

import http.client
import io
import json
import threading
from http.server import HTTPServer
from unittest.mock import Mock

import pytest

import server as srv

# Independent route expectations: aliases and call signatures are API contracts.
POST_ROUTES = [
    ("/api/deploy", "handle_api_deploy", None),
    ("/api/remove", "handle_api_remove", None),
    ("/api/panic-reset", "handle_api_remove", None),
    ("/api/optimize-vscode", "handle_api_optimize_vscode", None),
    ("/api/undo", "handle_api_undo", None),
    ("/api/save-config", "handle_api_save_config", None),
    ("/api/save-workflow-preference", "handle_api_save_workflow_preference", None),
    (
        "/api/save-codex-context-preference",
        "handle_api_save_codex_context_preference",
        None,
    ),
    (
        "/api/save-global-context-preference",
        "handle_api_save_global_context_preference",
        None,
    ),
    ("/api/agent-launch/preview", "handle_api_agent_launch_preview", None),
    (
        "/api/conversation-context/discover",
        "handle_api_conversation_context",
        ("discover",),
    ),
    (
        "/api/conversation-context/sample",
        "handle_api_conversation_context",
        ("sample",),
    ),
    ("/api/working-set/preview", "handle_api_working_set_preview", None),
    ("/api/working-set/apply", "handle_api_working_set_apply", None),
    ("/api/working-set/reverse", "handle_api_working_set_reverse", None),
    ("/api/save-local-preferences", "handle_api_save_local_preferences", None),
    ("/api/git-init", "handle_api_git_init", None),
    ("/api/force-shield", "handle_api_manual_exclusions", ("apply",)),
    ("/api/stream-logs", "handle_api_stream_logs", ()),
    ("/api/runtime/preview", "handle_api_runtime_adapter", ("preview",)),
    ("/api/runtime/apply", "handle_api_runtime_adapter", ("apply",)),
    ("/api/runtime/reverse", "handle_api_runtime_adapter", ("reverse",)),
    ("/api/antigravity-hooks/preview", "handle_api_antigravity_hooks", ("preview",)),
    ("/api/antigravity-hooks/apply", "handle_api_antigravity_hooks", ("apply",)),
    (
        "/api/antigravity-hooks/preview-reverse",
        "handle_api_antigravity_hooks",
        ("preview-reverse",),
    ),
    ("/api/antigravity-hooks/reverse", "handle_api_antigravity_hooks", ("reverse",)),
]


@pytest.fixture
def request_handler():
    handler = srv.ShieldProHandler.__new__(srv.ShieldProHandler)
    handler.path = "/api/save-config"
    handler.headers = {"X-AnisGuard-Token": srv.API_TOKEN, "Content-Length": "2"}
    handler.rfile = Mock(wraps=io.BytesIO(b"{}"))
    handler.send_json = Mock()
    handler.send_error = Mock()
    for name in {route[1] for route in POST_ROUTES}:
        setattr(handler, name, Mock())
    return handler


def _set_body(handler, body):
    handler.rfile = Mock(wraps=io.BytesIO(body))
    handler.headers["Content-Length"] = str(len(body))


def _assert_no_dispatch(handler):
    for name in {route[1] for route in POST_ROUTES}:
        getattr(handler, name).assert_not_called()


@pytest.mark.parametrize("path,name,action", POST_ROUTES)
@pytest.mark.parametrize("query", ["", "?preview=true&path=%2Fsomewhere"])
def test_post_route_signatures(request_handler, path, name, action, query):
    handler = request_handler
    handler.path = path + query
    params = {"path": "/isolated/example", "enabled": False, "count": 3}
    _set_body(handler, json.dumps(params).encode())
    if path == "/api/undo":
        port = 8765
        headers = http.client.HTTPMessage()
        for header, value in handler.headers.items():
            headers[header] = value
        headers["Host"] = f"127.0.0.1:{port}"
        handler.headers = headers
        handler.server = Mock(server_port=port)

    handler.do_POST()

    args = () if action == () else (params, *(action or ()))
    getattr(handler, name).assert_called_once_with(*args)
    for other in {route[1] for route in POST_ROUTES} - {name}:
        getattr(handler, other).assert_not_called()
    handler.send_json.assert_not_called()
    handler.send_error.assert_not_called()


@pytest.mark.parametrize("token", [None, "incorrect-token"])
def test_authentication_precedes_body_and_route_checks(request_handler, token):
    handler = request_handler
    handler.path = "/api/plugin-context/inventory"
    handler.headers["Content-Length"] = "not-a-length"
    if token is None:
        del handler.headers["X-AnisGuard-Token"]
    else:
        handler.headers["X-AnisGuard-Token"] = token

    handler.do_POST()

    handler.send_json.assert_called_once_with(
        {"error": "Unauthorized: missing or invalid X-AnisGuard-Token"}, 403
    )
    handler.rfile.read.assert_not_called()
    _assert_no_dispatch(handler)


def test_get_only_inventory_rejects_before_reading_body(request_handler):
    handler = request_handler
    handler.path = "/api/plugin-context/inventory?filter=all"
    handler.headers["Content-Length"] = "invalid"

    handler.do_POST()

    handler.send_json.assert_called_once_with(
        {"error": "Capability catalogue is GET-only"}, 405
    )
    handler.rfile.read.assert_not_called()
    _assert_no_dispatch(handler)


@pytest.mark.parametrize(
    "path",
    [
        "/unknown",
        "/api/deploy/",
        "/api/runtime/unknown",
        "/api/antigravity-hooks/apply/extra",
    ],
)
def test_unknown_paths_are_not_prefix_matched(request_handler, path):
    request_handler.path = path
    request_handler.do_POST()
    request_handler.send_error.assert_called_once_with(404, "Endpoint Not Found")
    _assert_no_dispatch(request_handler)


@pytest.mark.parametrize(
    "body,content_type,params",
    [
        (b"", "application/json", {}),
        (b" \n\t", "application/json", {}),
        (
            b'{"enabled":false,"text":"caf\xc3\xa9"}',
            "application/json",
            {"enabled": False, "text": "caf\u00e9"},
        ),
        (b'```json\n{"enabled":true}\n```', "application/json", {"enabled": True}),
        (
            b"path=%2Fexample&mode=first&mode=second",
            "application/x-www-form-urlencoded",
            {"path": "/example", "mode": "first"},
        ),
        (b"field-with-no-value", "application/x-www-form-urlencoded", {}),
    ],
)
def test_existing_object_and_form_decoding(request_handler, body, content_type, params):
    _set_body(request_handler, body)
    request_handler.headers["Content-Type"] = content_type
    request_handler.do_POST()
    request_handler.handle_api_save_config.assert_called_once_with(params)


def test_untyped_form_is_refused_before_dispatch(request_handler):
    _set_body(request_handler, b"enabled=true")
    request_handler.do_POST()
    assert request_handler.send_json.call_args.args[1] == 400
    _assert_no_dispatch(request_handler)


def test_missing_content_length_does_not_read_body(request_handler):
    del request_handler.headers["Content-Length"]
    request_handler.do_POST()
    request_handler.rfile.read.assert_not_called()
    request_handler.handle_api_save_config.assert_called_once_with({})


def test_endpoint_failure_is_not_misreported_as_a_bad_request(request_handler):
    request_handler.handle_api_save_config.side_effect = ValueError("endpoint failure")
    with pytest.raises(ValueError, match="endpoint failure"):
        request_handler.do_POST()
    request_handler.send_json.assert_not_called()


@pytest.mark.parametrize("length", ["invalid", "1.5", "-1"])
def test_invalid_length_is_rejected_before_read_or_dispatch(request_handler, length):
    request_handler.headers["Content-Length"] = length
    request_handler.do_POST()
    assert request_handler.send_json.call_args.args[1] == 400
    request_handler.rfile.read.assert_not_called()
    _assert_no_dispatch(request_handler)


@pytest.mark.parametrize("body", [b"\xff", b"[]", b"null", b"true", b"42", b'"text"'])
def test_invalid_encoding_or_non_object_is_rejected_before_dispatch(
    request_handler, body
):
    _set_body(request_handler, body)
    request_handler.do_POST()
    assert request_handler.send_json.call_args.args[1] == 400
    _assert_no_dispatch(request_handler)


@pytest.fixture
def post_http_server():
    class IsolatedHandler(srv.ShieldProHandler):
        def handle_api_save_config(self, params):
            self.send_json({"dispatched": params})

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), IsolatedHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.mark.parametrize(
    "body,length,expected_status",
    [
        (b"{}", "2", 200),
        (b"", "invalid", 400),
        (b"", "-1", 400),
        (b"\xff", "1", 400),
        (b"[]", "2", 400),
    ],
)
def test_http_response_survives_bad_request(
    post_http_server, body, length, expected_status
):
    connection = http.client.HTTPConnection(*post_http_server, timeout=5)
    try:
        connection.request(
            "POST",
            "/api/save-config",
            body=body,
            headers={"X-AnisGuard-Token": srv.API_TOKEN, "Content-Length": length},
        )
        response = connection.getresponse()
        result = json.loads(response.read())
        assert response.status == expected_status
        assert ("error" in result) == (expected_status == 400)
        assert ("dispatched" in result) == (expected_status == 200)
    finally:
        connection.close()
