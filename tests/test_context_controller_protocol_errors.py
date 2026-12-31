import io
import json

from anisguard.controller import context_controller_engine


class DummyEngine:
    def dispatch(self, _request):
        raise AssertionError("ping should not dispatch a controller operation")


def test_array_tools_call_params_returns_invalid_params_and_keeps_serving():
    reader = io.BytesIO(
        b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":[]}\n'
        b'{"jsonrpc":"2.0","id":2,"method":"ping"}\n'
    )
    writer = io.BytesIO()

    context_controller_engine.serve_lines(DummyEngine(), reader, writer, mcp=True)

    responses = [json.loads(line) for line in writer.getvalue().splitlines()]
    assert responses == [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "error": {"code": -32602, "message": "tools/call params must be an object"},
        },
        {"jsonrpc": "2.0", "id": 2, "result": {}},
    ]
