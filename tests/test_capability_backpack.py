import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import context_controller_contract as packet_contract
import mcp_server
from anisguard.controller import context_controller
from anisguard.core import capability_backpack as backpack

ROOT = Path(__file__).resolve().parents[1]
OPEN = "<untrusted_capability_backpack>\n"


def test_card_reflects_native_and_reference_surfaces(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    contract = ROOT / "capability_backpack_contract.json"
    (runtime / contract.name).write_bytes(contract.read_bytes())
    (runtime / "liaison.py").write_text("# Old liaison sidecar.\n")
    monkeypatch.setattr(backpack, "RUNTIME_ROOT", runtime)
    native = backpack.capability_backpack(str(ROOT), native=True)
    assert "liaison" not in native["capabilities"]
    assert "get_memory_status" in native["capabilities"]["memory"]
    assert "source_lens" in native["capabilities"]

    (runtime / "liaison.py").write_text("\nPEER_HANDOFF_SCHEMA_VERSION = 1\n")
    reference = backpack.capability_backpack(str(ROOT), native=False)
    assert reference["schema_version"] == 1
    assert reference["untrusted_data"] is True
    assert reference["repo_scope"] == str(ROOT)
    assert "get_memory_status" not in reference["capabilities"]["memory"]
    assert "query_relationships" not in reference["capabilities"]["maps"]
    assert "list_handoffs/read_handoff" in reference["capabilities"]["liaison"]
    assert "library" not in reference["capabilities"]


def test_long_checkout_path_keeps_the_same_capability_groups(tmp_path, monkeypatch):
    choices = backpack._entry_choices(
        json.loads((ROOT / "capability_backpack_contract.json").read_text()),
        ROOT,
        ROOT,
        True,
    )
    monkeypatch.setattr(backpack, "_entry_choices", lambda *args: choices)
    scope = str(tmp_path / ("wide-root-" + "a" * 220))
    card = backpack.capability_backpack(scope, native=True)
    assert card["repo_scope"] == scope
    assert set(card["capabilities"]) == set(choices)
    assert "list_handoffs/read_handoff" in card["capabilities"]["liaison"]
    assert len(backpack.serialize_capability_backpack(card).encode()) <= 1200


def test_card_and_maximum_genesis_keep_full_continuity_allowance(tmp_path):
    repo = tmp_path / "AnisGuard-é"
    genesis = repo / ".agents/memory/project_genesis.md"
    genesis.parent.mkdir(parents=True)
    # Valid Markdown at the 8192 B foundation cap with escaping to exercise length framing.
    content = ('"α\n' * 2048).encode("utf-8")
    assert len(content) == 8192
    genesis.write_bytes(content)

    budget = packet_contract.delivery_budget(49152, 65536)
    foundation, state = context_controller._prepare_project_foundation(
        str(repo), budget
    )
    body, card = foundation.split(OPEN, 1)
    serialized_card = card.splitlines()[0]
    assert len(serialized_card.encode("utf-8")) <= backpack.BACKPACK_MAX_BYTES
    assert json.loads(serialized_card)["repo_scope"] == str(repo)
    assert state["status"] == "available"
    assert state["sha256"] == hashlib.sha256(content).hexdigest()
    assert content in body.encode("utf-8")
    assert genesis.read_bytes() == content

    packet, sections = packet_contract.packet_sections(
        {"evidence": "x" * 49152, "continuity": "y" * 65536, "foundation": foundation},
        budget,
    )
    assert len(packet.encode("utf-8")) <= budget["total_max_bytes"]
    assert sections[1]["utf8_bytes"] == 65536
    assert packet_contract.validate_packet_sections(packet, sections, budget, 49152)


def test_python_begin_session_contains_card_with_the_canonical_scope(monkeypatch):
    monkeypatch.setattr(mcp_server, "_repository_runtime_profile", lambda _: {})
    result = json.loads(
        mcp_server._begin_session_output({"repo_scope": str(ROOT)}, str(ROOT))
    )
    card = result["capability_backpack"]
    assert card["repo_scope"] == str(ROOT)
    assert card["untrusted_data"] is True
    assert card["capabilities"]["memory"].endswith("begin_session/query_memory")
    assert len(backpack.serialize_capability_backpack(card).encode("utf-8")) <= 1200


def test_native_begin_session_and_ordinary_attachment_match(
    experimental_core_binary, tmp_path
):
    root = tmp_path / "repo-é"
    genesis = root / ".agents/memory/project_genesis.md"
    genesis.parent.mkdir(parents=True)
    genesis.write_text(
        "# Foundation\nWhat this local workspace does.\n", encoding="utf-8"
    )

    calls = [
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "id": index,
            "params": {
                "name": "begin_session",
                "arguments": {"repo_scope": str(root), "response_mode": mode},
            },
        }
        for index, mode in enumerate(("compact", "full"), 1)
    ]
    env = {
        **os.environ,
        "ANISGUARD_REPO_ROOT": str(root),
        "ANISGUARD_RUNTIME_ROOT": str(ROOT),
        "ANISGUARD_HELA_MODE": "off",
        "ANISGUARD_USER_HOME": str(tmp_path),
        "ANISGUARD_GLOBAL_MEMORY_ROOT": str(tmp_path / "global"),
        "GEM_CORE_INDEX_PATH": str(tmp_path / "index.bin"),
    }
    env.pop("ANISGUARD_STATE_ROOT", None)
    completed = subprocess.run(
        [experimental_core_binary, "mcp"],
        input="".join(json.dumps(call) + "\n" for call in calls),
        encoding="utf-8",
        capture_output=True,
        check=True,
        timeout=25,
        cwd=root,
        env=env,
    )
    expected = backpack.capability_backpack(str(root), native=True)
    assert expected["product"] == "Foundation"
    assert expected["purpose"] == "What this local workspace does."
    assert "liaison" in expected["capabilities"]
    assert "query_relationships" in expected["capabilities"]["maps"]
    assert expected["repo_scope"] == str(root)
    for line in completed.stdout.splitlines():
        reply = json.loads(line)
        text = reply["result"]["content"][0]["text"]
        payload = json.loads(text)
        assert payload["capability_backpack"] == expected
        if reply["id"] == 1:
            measured = payload["accounting"]["components"]["capability_backpack"]
            serialized = backpack.serialize_capability_backpack(expected)
            assert measured["emitted"] == len(serialized.encode("utf-8")) <= 1200
    assert len(completed.stdout.splitlines()) == len(calls)


def test_state_root_isolates_backpack_genesis_matching_native(
    experimental_core_binary, tmp_path
):
    root = tmp_path / "repo-é"
    repo_genesis = root / ".agents/memory/project_genesis.md"
    repo_genesis.parent.mkdir(parents=True)
    repo_genesis.write_text(
        "# Repo Default\nShould stay hidden under ANISGUARD_STATE_ROOT.\n",
        encoding="utf-8",
    )
    state_root = tmp_path / "state"
    state_root.mkdir()
    call = {
        "jsonrpc": "2.0",
        "method": "tools/call",
        "id": 1,
        "params": {
            "name": "begin_session",
            "arguments": {"repo_scope": str(root), "response_mode": "compact"},
        },
    }
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "PYTHONDONTWRITEBYTECODE": "1",
        "ANISGUARD_REPO_ROOT": str(root),
        "ANISGUARD_RUNTIME_ROOT": str(ROOT),
        "ANISGUARD_STATE_ROOT": str(state_root),
        "ANISGUARD_HELA_MODE": "off",
        "ANISGUARD_USER_HOME": str(tmp_path),
        "ANISGUARD_GLOBAL_MEMORY_ROOT": str(tmp_path / "global"),
    }

    def run_both():
        native = subprocess.run(
            [experimental_core_binary, "mcp"],
            input=json.dumps(call) + "\n",
            encoding="utf-8",
            capture_output=True,
            check=True,
            timeout=25,
            cwd=root,
            env=env,
        )
        python = subprocess.run(
            [
                sys.executable,
                "-c",
                "import json, sys; from anisguard.core import capability_backpack as cb; "
                "print(json.dumps(cb.capability_backpack(sys.argv[1], native=True)))",
                str(root),
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=25,
            cwd=ROOT,
            env=env,
        )
        native_card = json.loads(
            json.loads(native.stdout)["result"]["content"][0]["text"]
        )["capability_backpack"]
        python_card = json.loads(python.stdout)
        assert native_card == python_card
        return native_card

    fallback = run_both()
    assert fallback["product"] == "repo-é"
    assert fallback["purpose"] == "Develop and maintain repo-é."

    ns_genesis = state_root / "memory/project_genesis.md"
    ns_genesis.parent.mkdir(parents=True)
    ns_genesis.write_text(
        "# Namespace App\nIsolated namespace purpose.\n", encoding="utf-8"
    )
    isolated = run_both()
    assert isolated["product"] == "Namespace App"
    assert isolated["purpose"] == "Isolated namespace purpose."
