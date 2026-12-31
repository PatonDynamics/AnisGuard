# ruff: noqa: F811, E501
"""Execution of PROFILE-GATE.json using authorized profiles developer and peerdev.

Validates:
1. Two pre-authorized human developer profiles: 'developer' and 'peerdev'.
2. Handle identity binding: opening separate handles for developer and peerdev.
3. Identity mismatch negative control: supplying peerdev on a developer-bound handle is refused.
4. Learning store isolation: developer learning does not leak into peerdev.
5. Causal transfer: developer receives conditional preference; peerdev does not.
6. Owner instruction override: explicit turn override changes preference for the turn without corrupting identity.
7. Clean closure of handles.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from anisguard.controller.context_controller_engine import ControllerEngine
from anisguard.core import developer_profile
from context_controller_contract import ControllerError
from tests.test_context_controller_engine import configurable_binary  # noqa: F401
from tests.test_t708_continuation_flow import _copy_canonical_task_sources
from tests.test_task_guidance_flow import turn


def test_developer_and_peerdev_profile_gate_protocol(
    tmp_path: Path, configurable_binary: Path
):
    repo = _copy_canonical_task_sources(tmp_path / "workspace")
    bin_path = configurable_binary
    client_id = "codex:workspace-shield"

    # 1. Authorize developer and peerdev profiles
    developer_profile.create_profile(
        repo,
        "developer",
        "Developer",
        role="senior_developer",
        style_preferences={
            "coding_style": "idiomatic",
            "explanation_detail": "first_principles",
            "test_preference": "rigorous",
        },
    )
    developer_profile.create_profile(
        repo,
        "peerdev",
        "PeerDev",
        role="developer",
        style_preferences={
            "coding_style": "modern",
            "explanation_detail": "concise",
            "test_preference": "focused",
        },
    )

    profiles = developer_profile.list_profiles(repo)
    profile_ids = {p["profile_id"] for p in profiles}
    assert "developer" in profile_ids
    assert "peerdev" in profile_ids

    # 2. Open separate handles for developer and peerdev with learning enabled
    with ControllerEngine(repo, bin_path, enable_learning=True) as engine:
        ack_developer = engine.scopes.open(client_id, developer_profile_id="developer")
        handle_developer = ack_developer["context_handle"]
        assert ack_developer["developer_profile_id"] == "developer"

        ack_peerdev = engine.scopes.open(client_id, developer_profile_id="peerdev")
        handle_peerdev = ack_peerdev["context_handle"]
        assert ack_peerdev["developer_profile_id"] == "peerdev"

        # 3. Identity mismatch negative control:
        # Supplying peerdev on a developer-bound handle MUST be refused.
        with pytest.raises(
            ControllerError, match="Mismatched developer profile identity"
        ):
            turn(
                engine,
                handle_developer,
                override={"developer_profile_id": "peerdev"},
                response_mode="diagnostic",
            )

        # 4. developer runs an ordinary turn -> generates episode in developer's isolated store
        res_developer_1 = turn(
            engine,
            handle_developer,
            text="Explain implementation of the diagnostic timing module.",
            response_mode="diagnostic",
        )
        assert res_developer_1["developer_profile_id"] == "developer"
        developer_episode_id = res_developer_1["episode_id"]
        assert developer_episode_id is not None

        developer_store = (
            repo
            / ".agents"
            / "experimental-controller"
            / "learning"
            / "profiles"
            / "developer"
        )
        peerdev_store = (
            repo
            / ".agents"
            / "experimental-controller"
            / "learning"
            / "profiles"
            / "peerdev"
        )
        shared_store = repo / ".agents" / "experimental-controller" / "learning"

        # Verify developer episode is only in developer's isolated folder
        assert (developer_store / "episodes" / f"{developer_episode_id}.json").exists()
        assert not (
            peerdev_store / "episodes" / f"{developer_episode_id}.json"
        ).exists()
        assert not (shared_store / "episodes" / f"{developer_episode_id}.json").exists()

        # 5. peerdev cannot access or review developer's episode
        with pytest.raises(ControllerError):
            engine._lab_dispatch(
                "lab_get_run",
                {
                    "run_id": developer_episode_id,
                    "context_handle": handle_peerdev,
                    "client_id": client_id,
                    "developer_profile_id": "peerdev",
                },
            )

        # 6. Apply reviewed conditional preference for developer: response_detail = detailed
        preview = engine._lab_dispatch(
            "lab_feedback_preview",
            {
                "run_id": developer_episode_id,
                "context_handle": handle_developer,
                "client_id": client_id,
                "developer_profile_id": "developer",
                "scope": "personal",
                "meaning": {"response_detail": "detailed"},
                "change_kind": "both",
            },
        )
        assert preview["proposed_changes"]["direct_preference_edit"] is True
        apply_receipt = engine._lab_dispatch(
            "lab_feedback_apply",
            {
                "preview_id": preview["preview_id"],
                "acknowledgement": preview["ack_sha256"],
                "reviewer": "Developer",
                "reviewer_kind": "owner",
                "context_handle": handle_developer,
                "client_id": client_id,
                "developer_profile_id": "developer",
            },
        )
        assert apply_receipt["receipt_id"] is not None

        # Verify developer store has the preference
        assert (developer_store / "current.json").exists()
        developer_current = json.loads(
            (developer_store / "current.json").read_text(encoding="utf-8")
        )
        assert len(developer_current["preferences"]) == 1
        assert developer_current["developer_profile_id"] == "developer"

        # Verify peerdev store has NO preferences (zero leakage)
        if (peerdev_store / "current.json").exists():
            peerdev_current = json.loads(
                (peerdev_store / "current.json").read_text(encoding="utf-8")
            )
            assert len(peerdev_current.get("preferences", [])) == 0

        # 7. peerdev runs a turn: peerdev does NOT see developer's preference
        res_peerdev = turn(
            engine,
            handle_peerdev,
            text="Explain implementation of the diagnostic timing module.",
            response_mode="diagnostic",
        )
        assert res_peerdev["developer_profile_id"] == "peerdev"
        peerdev_prefs = [
            p["meaning"].get("response_detail")
            for p in res_peerdev.get("personal_context", {}).get("preferences", [])
        ]
        assert "detailed" not in peerdev_prefs

        # 8. developer runs a turn: developer DOES see the learned preference
        res_developer_2 = turn(
            engine,
            handle_developer,
            text="Explain implementation of the diagnostic timing module.",
            response_mode="diagnostic",
        )
        assert res_developer_2["developer_profile_id"] == "developer"
        developer_prefs = [
            p["meaning"].get("response_detail")
            for p in res_developer_2.get("personal_context", {}).get("preferences", [])
        ]
        assert "detailed" in developer_prefs

        # 9. Owner instruction override negative control:
        # An explicit override on developer handle overrides settings for this turn,
        # but developer identity remains developer and stored preferences are not corrupted.
        res_developer_override = turn(
            engine,
            handle_developer,
            override={"task_guidance": "off"},
            text="Summarize the timing changes briefly. Override: be concise.",
            response_mode="diagnostic",
        )
        assert res_developer_override["developer_profile_id"] == "developer"
        assert res_developer_override["task_guidance"]["mode"] == "off"

        # Verify developer stored preference was NOT overwritten
        developer_current_after = json.loads(
            (developer_store / "current.json").read_text(encoding="utf-8")
        )
        assert len(developer_current_after["preferences"]) == 1
        assert (
            developer_current_after["preferences"][0]["meaning"]["response_detail"]
            == "detailed"
        )

        # 10. Clean close for both handles
        close_developer = engine.dispatch(
            {
                "op": "close",
                "repo_scope": str(repo),
                "client_id": client_id,
                "context_handle": handle_developer,
            }
        )
        assert close_developer.get("closed") is True

        close_peerdev = engine.dispatch(
            {
                "op": "close",
                "repo_scope": str(repo),
                "client_id": client_id,
                "context_handle": handle_peerdev,
            }
        )
        assert close_peerdev.get("closed") is True
