"""The ordinary route must validate its caller before querying or capturing."""

import pytest

from context_controller_contract import ControllerError
from context_controller_host import run_current_turn


class UntouchedController:
    def __init__(self, repo):
        self.repo = repo
        self.calls = []

    def dispatch(self, message):
        self.calls.append(message)
        raise AssertionError("Refused caller must never reach dispatch")


@pytest.mark.parametrize(
    "scope_kind", ["missing", "foreign", "relative", "noncanonical", "symlink"]
)
def test_scope_refusal_precedes_open_query_and_capture(tmp_path, scope_kind):
    bound = tmp_path / "bound"
    bound.mkdir()
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(bound, target_is_directory=True)
    controller = UntouchedController(bound)
    arguments = {
        "request": {
            "text": "Fix it.",
            "project_purpose": "Build the personal context engine.",
        }
    }
    values = {
        "foreign": str(foreign),
        "relative": "bound",
        "noncanonical": str(bound) + "/../bound",
        "symlink": str(alias),
    }
    if scope_kind != "missing":
        arguments["repo_scope"] = values[scope_kind]
    with pytest.raises(ControllerError, match="repo_scope"):
        run_current_turn(controller, arguments)
    assert controller.calls == []
    assert list(bound.iterdir()) == []


def test_matching_caller_passes_scope_guard_to_dispatch(tmp_path):
    controller = UntouchedController(tmp_path)
    with pytest.raises(AssertionError, match="dispatch"):
        run_current_turn(
            controller,
            {
                "repo_scope": str(tmp_path),
                "request": {
                    "text": "Inspect current source.",
                    "project_purpose": "Maintain useful context.",
                },
            },
        )
    assert [message["op"] for message in controller.calls] == ["open"]
