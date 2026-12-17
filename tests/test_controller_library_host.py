import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from context_controller_contract import ControllerError, validate_request  # noqa: E402
from context_controller_host import HOST_TURN, REQUEST, build_host_request  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
FOREGROUND = "Open the explicitly selected source file."


def request_for(repo: Path, active_path: str):
    return {
        "schema_version": 1,
        "request_id": "active-path-contract",
        "repo_scope": str(repo),
        "text": FOREGROUND,
        "project_purpose": "Keep source evidence inside the bound repository.",
        "observations": [],
        "constraints": [],
        "host_context": {
            "current_request": FOREGROUND,
            "active_path": active_path,
        },
    }


def test_schema_to_host_builder_to_request_validation_preserves_foreground():
    turn = {
        "text": FOREGROUND,
        "project_purpose": "Keep source evidence inside the bound repository.",
        "host_context": {
            "current_request": FOREGROUND,
            "active_path": "context_controller_contract.py",
        },
    }

    host_context_schema = HOST_TURN["properties"]["host_context"]
    assert host_context_schema["properties"]["active_path"] == {
        "type": "string",
        "minLength": 1,
        "maxLength": 512,
    }
    assert "active_path" not in HOST_TURN["properties"]
    assert REQUEST["properties"]["host_context"] == host_context_schema

    built = build_host_request(SimpleNamespace(repo=REPO), turn)
    validated = validate_request(built)

    assert built["text"] == FOREGROUND
    assert validated["text"] == FOREGROUND
    assert validated["host_context"]["current_request"] == FOREGROUND
    assert validated["host_context"]["active_path"] == "context_controller_contract.py"


def test_active_path_is_not_guessed_from_foreground_and_legacy_context_is_unchanged():
    turn = {
        "text": "Please open context_controller_contract.py and inspect it.",
        "project_purpose": "Keep source evidence inside the bound repository.",
        "conversation_context": "The source file was named explicitly in prose.",
    }

    built = build_host_request(SimpleNamespace(repo=REPO), turn)

    assert "active_path" not in built["host_context"]
    assert built["text"] == (
        "Please open context_controller_contract.py and inspect it.\n\n"
        "Relevant conversation context:\n"
        "The source file was named explicitly in prose."
    )


@pytest.mark.parametrize(
    "active_path",
    [
        "",
        "   ",
        "/etc/passwd",
        str(REPO / "context_controller_contract.py"),
        "../workspace-shield/context_controller_contract.py",
        "./context_controller_contract.py",
        "nested//source.py",
        "nested/../source.py",
        "C:/foreign/source.py",
        "nested\\source.py",
        "missing_source.py",
    ],
)
def test_invalid_active_paths_are_refused_after_repository_binding(active_path):
    with pytest.raises(ControllerError):
        validate_request(request_for(REPO, active_path))


def test_active_path_rejects_symlinks_and_non_files(tmp_path):
    source = tmp_path / "source.py"
    source.write_text("value = 1\n", encoding="utf-8")
    (tmp_path / "linked.py").symlink_to(source)

    with pytest.raises(ControllerError, match="Symlink"):
        validate_request(request_for(tmp_path, "linked.py"))
    with pytest.raises(ControllerError):
        validate_request(request_for(tmp_path, "."))
    with pytest.raises(ControllerError):
        validate_request(request_for(tmp_path, "missing.py"))


def test_active_path_has_only_the_nested_host_context_location():
    assert "active_path" not in HOST_TURN["properties"]
    with pytest.raises(ControllerError, match="ordinary-turn request fields"):
        build_host_request(
            SimpleNamespace(repo=REPO),
            {
                "text": FOREGROUND,
                "project_purpose": "Keep source evidence inside the bound repository.",
                "active_path": "context_controller_contract.py",
            },
        )


def test_evaluation_labels_remain_rejected_inside_host_context():
    value = request_for(REPO, "context_controller_contract.py")
    value["host_context"]["labels"] = ["source"]

    with pytest.raises(ControllerError, match="Evaluation label"):
        validate_request(value)
