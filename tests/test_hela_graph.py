"""Unit tests for hela_graph module."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from anisguard.core import hela_graph


def test_parse_hela_state_with_mock_data(tmp_path: Path):
    agents_dir = tmp_path / ".agents"
    agents_dir.mkdir()
    state_file = agents_dir / "anisguard-hela-state-v2.txt"

    # Hex paths
    core_hex = (
        str(tmp_path / ".agents" / "memory" / "core_memory.md").encode("utf-8")
    ).hex()
    ep_hex = (
        str(tmp_path / ".agents" / "memory" / "episodic_memory.md").encode("utf-8")
    ).hex()
    src_hex = (str(tmp_path / "server.py").encode("utf-8")).hex()

    content = f"""ANISGUARD_HELA_STATE_V2
retrievals 150
nodes 3
node node-1 {core_hex} 10 core 1000 1005 12 1 0
node node-2 {ep_hex} 45 episodic 1001 1006 8 1 0
node node-3 {src_hex} 120 repository_evidence 1002 1007 3 1 0
edge node-1 node-2 0.0825 4 10 20
edge node-1 node-3 0.0210 1 15 15
"""
    state_file.write_text(content, encoding="utf-8")

    result = hela_graph.parse_hela_state(tmp_path, limit=10)
    assert result["success"] is True
    assert result["repo_scope"] == str(tmp_path)

    nodes = result["nodes"]
    edges = result["edges"]
    assert len(nodes) == 3
    assert len(edges) == 2

    # Node 1 is top ranked (retrievals: 12)
    top_node = nodes[0]["data"]
    assert top_node["id"] == "node-1"
    assert top_node["tier"] == "core"
    assert top_node["retrievals"] == 12
    assert "core_memory.md" in top_node["path"]
    assert "Core Memory Invariant" in top_node["everyday_title"]

    # Edges check
    edge1 = edges[0]["data"]
    assert edge1["source"] == "node-1"
    assert edge1["target"] == "node-2"
    assert edge1["coactivations"] == 4
    assert edge1["weight"] == 0.0825

    # Stats check
    stats = result["stats"]
    assert stats["total_nodes"] == 3
    assert stats["total_edges"] == 2
    assert stats["total_retrievals"] == 150


def test_parse_hela_state_fallback(tmp_path: Path):
    # Empty repo without hela state file
    mem_dir = tmp_path / ".agents" / "memory"
    mem_dir.mkdir(parents=True)
    (mem_dir / "core_memory.md").write_text("# Core Memory\n")

    result = hela_graph.parse_hela_state(tmp_path)
    assert result["success"] is True
    assert result["stats"]["source"] == "memory_baseline_synthesis"
    assert len(result["nodes"]) >= 2
    assert len(result["edges"]) >= 1


def test_parse_hela_state_symlink_rejection(tmp_path: Path):
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    link_dir = tmp_path / "symlink"
    link_dir.symlink_to(real_dir)

    with pytest.raises(ValueError, match="Repository path must not contain symlinks"):
        hela_graph.parse_hela_state(link_dir)


@pytest.mark.skipif(
    os.name != "posix", reason="Spatial access uses POSIX file descriptors"
)
def test_spatial_passages_require_current_scoped_memory_blocks(tmp_path: Path):
    memory = tmp_path / ".agents" / "memory"
    memory.mkdir(parents=True)
    core = memory / "core_memory.md"
    current = b"## Current decision\nKeep the verified record.\n\n"
    core.write_bytes(
        b"# Core\n\n" + current + b"## Other decision\nUnrelated record.\n"
    )
    genesis = memory / "project_genesis.md"
    foundation = b"# Foundation\nRepository purpose and boundaries.\n"
    genesis.write_bytes(foundation)
    nested = tmp_path / "nested" / ".agents" / "memory" / "project_genesis.md"
    nested.parent.mkdir(parents=True)
    nested.write_bytes(foundation)
    source = tmp_path / "example.py"
    source.write_bytes(b"def example():\n    return 'source'\n")

    rows = [
        (hela_graph._native_memory_id(core, 3, current), core, 3, "core"),
        (
            hela_graph._native_memory_id(core, 3, b"## Old decision\nObsolete.\n"),
            core,
            3,
            "core",
        ),
        ("node-inside-block", core, 4, "core"),
        (hela_graph._native_memory_id(genesis, 1, foundation), genesis, 1, "genesis"),
        (hela_graph._native_memory_id(nested, 1, foundation), nested, 1, "genesis"),
        (
            "node-foreign",
            tmp_path.parent / ".agents/memory/project_genesis.md",
            1,
            "genesis",
        ),
        ("node-missing", memory / "archival_memory.md", 1, "archival"),
        ("node-source", source, 1, "repository_evidence"),
        ("node-corrupt", tmp_path / "corrupt\0.py", 1, "repository_evidence"),
    ]
    state = memory.parent / "anisguard-hela-state-v2.txt"
    state.write_text(
        "\n".join(
            f"node {node_id} {os.fsencode(path).hex()} {line} {kind} 1 1 1 1 0"
            for node_id, path, line, kind in rows
        ),
        encoding="utf-8",
    )

    graph = hela_graph.parse_hela_state(tmp_path, scoped_read=True)
    nodes = {row["data"]["id"]: row["data"] for row in graph["nodes"]}
    passages = dict(
        (node["id"], text)
        for node, text in hela_graph._spatial_passages(tmp_path, graph["nodes"])
    )

    assert set(passages) == {rows[0][0], rows[3][0], "node-source"}
    assert passages[rows[0][0]] == current.decode()
    assert passages[rows[3][0]] == foundation.decode()
    assert nodes[rows[0][0]]["memory_record_lines"] == [3, 5]
    assert "source_sha256" not in nodes[rows[3][0]]
    assert (
        nodes["node-source"]["source_sha256"]
        == hashlib.sha256(source.read_bytes()).hexdigest()
    )
    assert nodes[rows[1][0]]["placement_reason"] == "stale_memory_anchor"
    assert nodes["node-inside-block"]["placement_reason"] == "stale_memory_anchor"
    assert nodes[rows[4][0]]["placement_reason"] == "excluded_source"
    assert nodes["node-foreign"]["placement_reason"] == "outside_repository"
    assert nodes["node-missing"]["placement_reason"] == "missing_source"
    assert nodes["node-corrupt"]["placement_reason"] == "unsafe_source"


@pytest.fixture
def moved_graph(tmp_path):
    memory = tmp_path / ".agents" / "memory"
    memory.mkdir(parents=True)
    core = memory / "core_memory.md"
    episodic = memory / "episodic_memory.md"
    archival = memory / "archival_memory.md"
    core_block = b"### Verified rule\nThis exact record moved within core.\n\n"
    duplicate = b"### Duplicate rule\nThis record appears in two locations.\n\n"
    originally_active = (
        b"### Episode 2026-11-18T09:03:21Z\n- Summary: An episode rotated across files.\n"
        b"- Temporal-status: active\n- Source: unit-test\n\n"
    )
    originally_active += b"\n" * 22
    archive_block = originally_active.replace(
        b"### Episode ", b"### Archived episode "
    ).replace(
        b"- Temporal-status: active\n",
        b"- Temporal-status: archived\n- Archived-at: 2026-11-19T09:03:21Z\n",
    )
    core.write_bytes(b"# Core\n\n" + core_block + duplicate + duplicate)
    episodic.write_bytes(b"# Current episodes\n\n### Episode current\nOther content.\n")
    # Several rounds of native append/rotation can add separators to the
    # archived body without changing its historical content.
    archive_block += b"\n" * 45
    archival.write_bytes(b"# Archive\n\n" + archive_block)
    rows = [
        (hela_graph._native_memory_id(core, 90, core_block), core, 90, "core"),
        (
            hela_graph._native_memory_id(episodic, 37, originally_active),
            episodic,
            37,
            "episodic",
        ),
        (hela_graph._native_memory_id(core, 23, duplicate), core, 23, "core"),
    ]
    state = memory.parent / "anisguard-hela-state-v2.txt"
    ids = [row[0] for row in rows]
    a, b = sorted(ids[:2])
    content = (
        "ANISGUARD_HELA_STATE_V2\nretrievals 5\nnodes 3\n"
        + "".join(
            f"node {node_id} {os.fsencode(file).hex()} {line} {kind} 1 2 3 1 0\n"
            for node_id, file, line, kind in rows
        )
        + f"edges 1\nedge {a} {b} 0.25 2 1 5\naccesses 1\naccess {ids[0]} 5\nevents 0\n"
    )
    state.write_text(content, encoding="utf-8")
    return state, core, episodic, archival, ids, archive_block


@pytest.mark.skipif(
    os.name != "posix", reason="Spatial access uses POSIX file descriptors"
)
def test_moved_native_anchors_remain_read_only_and_ambiguous_stays_unplaced(
    tmp_path, moved_graph
):
    state, _, _, _, ids, archive_block = moved_graph
    original = state.read_bytes()
    graph = hela_graph.parse_hela_state(tmp_path, scoped_read=True)
    passages = {
        row["id"]: text
        for row, text in hela_graph._spatial_passages(tmp_path, graph["nodes"])
    }
    nodes = {node["data"]["id"]: node["data"] for node in graph["nodes"]}
    assert set(passages) == set(ids[:2])
    assert passages[ids[1]] == archive_block.decode()
    assert nodes[ids[0]]["recorded_anchor"]["line"] == 90
    assert nodes[ids[0]]["line"] == 3
    assert nodes[ids[1]]["path"] == ".agents/memory/archival_memory.md"
    assert nodes[ids[1]]["anchor_status"] == "reanchored_read_view"
    assert nodes[ids[2]]["placement_reason"] == "ambiguous_memory_anchor"
    assert state.read_bytes() == original
    assert not (tmp_path / ".codex").exists()


@pytest.mark.skipif(
    os.name != "posix", reason="Graph repair uses native POSIX writer locks"
)
def test_reviewed_reanchor_rekeys_graph_and_preserves_a_reversible_preimage(
    tmp_path, moved_graph
):
    state, _, _, archival, ids, _ = moved_graph
    original = state.read_bytes()
    preview = hela_graph.reanchor_stale(tmp_path, "preview")
    assert len(preview["moves"]) == 2
    assert preview["unresolved"] == {"ambiguous_memory_anchor": 1}
    assert state.read_bytes() == original
    assert not (tmp_path / ".codex").exists()

    archive_data = archival.read_bytes()
    archival.write_bytes(archive_data.replace(b"rotated", b"changed"))
    with pytest.raises(hela_graph.ReanchorConflict, match="changed"):
        hela_graph.reanchor_stale(tmp_path, "apply", preview["preview_id"])
    archival.write_bytes(archive_data)
    assert state.read_bytes() == original

    applied = hela_graph.reanchor_stale(tmp_path, "apply", preview["preview_id"])
    receipt_path = tmp_path / applied["receipt"]
    receipt = json.loads(receipt_path.read_bytes())
    moved = {item["old_id"]: item["new_id"] for item in receipt["moves"]}
    assert receipt["status"] == "applied"
    assert (receipt_path.parent / "graph.before").read_bytes() == original
    current = state.read_bytes()
    assert hashlib.sha256(current).hexdigest() == receipt["post_sha256"]
    assert ids[0].encode() not in current and ids[1].encode() not in current
    a, b = sorted(moved.values())
    assert f"edge {a} {b} 0.25 2 1 5\n".encode() in current
    assert f"access {moved[ids[0]]} 5\n".encode() in current

    state.write_bytes(current.replace(b"retrievals 5", b"retrievals 6"))
    with pytest.raises(hela_graph.ReanchorConflict, match="changed"):
        hela_graph.reanchor_stale(tmp_path, "reverse", applied["receipt_id"])
    state.write_bytes(current)
    hela_graph.reanchor_stale(tmp_path, "reverse", applied["receipt_id"])
    assert state.read_bytes() == original
    assert (receipt_path.parent / "graph.reverse-before").read_bytes() == current
    assert json.loads(receipt_path.read_bytes())["status"] == "reversed"


@pytest.mark.skipif(
    os.name != "posix", reason="Graph repair uses native POSIX writer locks"
)
def test_reanchor_preview_holds_nodes_with_historical_review_references(
    tmp_path, moved_graph
):
    state, _, _, archival, ids, _ = moved_graph
    original = state.read_bytes()
    state.write_bytes(
        original.replace(
            b"events 0\n",
            (
                f"events 1\nevent hela-receipt-1 {ids[0]} automatic_reactivate 4 0 1 1 0 2d\n"
            ).encode(),
        )
    )
    archival.parent.joinpath("hela_consolidation_candidates.md").write_text(
        f"- Hub-node: {ids[1]}\n"
    )
    preview = hela_graph.reanchor_stale(tmp_path, "preview")
    assert preview["moves"] == []
    assert {row["reason"] for row in preview["held"]} == {"historical_reference"}


@pytest.mark.skipif(
    os.name != "posix", reason="Graph repair uses native POSIX writer locks"
)
@pytest.mark.parametrize("phase", ["preimage_only", "pending", "published"])
def test_reanchor_retries_exact_receipt_after_interrupted_publication(
    tmp_path, moved_graph, monkeypatch, phase
):
    state, _, _, _, _, _ = moved_graph
    original = state.read_bytes()
    preview_id = hela_graph.reanchor_stale(tmp_path, "preview")["preview_id"]
    recovery = tmp_path / ".codex" / "recovery" / "hela-reanchor" / preview_id
    publish = hela_graph._publish_bytes

    def interrupt(directory, name, data, *args, **kwargs):
        if phase == "preimage_only" and name == "receipt.json":
            raise OSError("simulated interruption")
        if phase == "pending" and name == state.name:
            raise OSError("simulated interruption")
        publish(directory, name, data, *args, **kwargs)
        if phase == "published" and name == state.name:
            raise OSError("simulated interruption")

    with monkeypatch.context() as patch:
        patch.setattr(hela_graph, "_publish_bytes", interrupt)
        with pytest.raises(OSError, match="simulated interruption"):
            hela_graph.reanchor_stale(tmp_path, "apply", preview_id)

    preimage = recovery / "graph.before"
    before_inode = preimage.stat().st_ino
    if phase == "published":
        assert state.read_bytes() != original
    else:
        assert state.read_bytes() == original
    applied = hela_graph.reanchor_stale(tmp_path, "apply", preview_id)
    assert applied["applied_count"] == 2
    assert preimage.read_bytes() == original
    assert preimage.stat().st_ino == before_inode
    assert json.loads((recovery / "receipt.json").read_bytes())["status"] == "applied"
    assert hela_graph.reanchor_stale(tmp_path, "apply", preview_id) == applied


@pytest.mark.skipif(
    os.name != "posix", reason="Graph repair uses native POSIX writer locks"
)
def test_reanchor_cancel_of_pending_original_preserves_the_graph(
    tmp_path, moved_graph, monkeypatch
):
    state, _, _, _, _, _ = moved_graph
    original = state.read_bytes()
    preview_id = hela_graph.reanchor_stale(tmp_path, "preview")["preview_id"]

    def interrupt(*args):
        raise hela_graph.ReanchorConflict("source proof drifted")

    with monkeypatch.context() as patch:
        patch.setattr(hela_graph, "_source_still_matches", interrupt)
        with pytest.raises(hela_graph.ReanchorConflict, match="source proof drifted"):
            hela_graph.reanchor_stale(tmp_path, "apply", preview_id)
    cancelled = hela_graph.reanchor_stale(tmp_path, "reverse", preview_id)
    assert cancelled["cancelled"] and not cancelled["reversed"]
    assert state.read_bytes() == original
    assert (
        json.loads((tmp_path / cancelled["receipt"]).read_bytes())["status"]
        == "cancelled"
    )
    with pytest.raises(hela_graph.ReanchorConflict, match="closed"):
        hela_graph.reanchor_stale(tmp_path, "apply", preview_id)


@pytest.mark.skipif(
    os.name != "posix", reason="Graph repair uses native POSIX writer locks"
)
@pytest.mark.parametrize(
    "before,after",
    [
        (b"core 1 2 3 1 0", b"core bad 2 3 1 0"),
        (b"core 1 2 3 1 0", b"cor! 1 2 3 1 0"),
        (b" 0.25 2 1 5", b" NaN 2 1 5"),
        (b"core 1 2 3 1 0", b"core 1 2 18446744073709551616 1 0"),
        (b" 90 core ", b" bad core "),
    ],
)
def test_malformed_native_graph_disables_maintenance(
    tmp_path, moved_graph, before, after
):
    state, _, _, _, _, _ = moved_graph
    assert hela_graph.parse_hela_state(tmp_path, scoped_read=True)["anchor_maintenance"]
    original = state.read_bytes().replace(before, after)
    state.write_bytes(original)
    graph = hela_graph.parse_hela_state(tmp_path, scoped_read=True)
    assert not graph["anchor_maintenance"]
    assert graph["anchor_maintenance_status"] == "malformed"
    with pytest.raises(hela_graph.ReanchorConflict, match="invalid native record"):
        hela_graph.reanchor_stale(tmp_path, "preview")
    assert state.read_bytes() == original


@pytest.mark.skipif(
    os.name != "posix", reason="Graph repair uses native POSIX writer locks"
)
def test_valid_empty_native_graph_reports_empty_maintenance(tmp_path, moved_graph):
    state, _, _, _, _, _ = moved_graph
    state.write_bytes(
        b"ANISGUARD_HELA_STATE_V2\nretrievals 0\nnodes 0\nedges 0\naccesses 0\nevents 0\n"
    )
    graph = hela_graph.parse_hela_state(tmp_path, scoped_read=True)
    assert not graph["anchor_maintenance"]
    assert graph["anchor_maintenance_status"] == "empty"
