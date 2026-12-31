"""Active goal boundary & cross-layer source community packing for AnisGuard."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from anisguard.controller.context_controller_intent import foreground_text
from context_controller_contract import digest


def active_goal_boundary(request: dict[str, Any]) -> dict[str, Any]:
    """Keep the supplied parent purpose open across component evidence checks."""
    return {
        "id": "project-purpose-"
        + digest(
            {"repo_scope": request["repo_scope"], "purpose": request["project_purpose"]}
        )[:32],
        "purpose": request["project_purpose"],
        "status": "active",
        "component_request_id": request["request_id"],
        "component_text": foreground_text(request),
        "completion_scope": "current_request_evidence_only",
        "component_evidence_closes_parent_goal": False,
        "parent_acceptance_evaluated": False,
    }


def _active_source_nodes(candidates: list[dict], root: Path) -> dict:
    """Project only verified native candidates into path and hash identities."""
    from anisguard.controller.context_controller import _relative
    from anisguard.core.repository_library import _file_kind

    nodes = {}
    for item in sorted(candidates, key=lambda row: (-row["score"], row["id"]))[:128]:
        path = _relative(item, root)
        if _file_kind(path) != "source":
            continue
        key = (path, item["source_sha256"])
        nodes.setdefault(key, item["id"])
    return nodes


def _source_adjacency(nodes, relations, observed) -> tuple[dict, int, int]:
    adjacency = {node: {} for node in nodes}
    linked = coactivated = 0
    for row in relations[:64]:
        source = (row["source_path"], row["source_sha256"])
        target = (row["target_path"], row["target_sha256"])
        if source not in adjacency or target not in adjacency or source == target:
            continue
        if target in adjacency[source]:
            continue
        joint = sum(source in sample and target in sample for sample in observed)
        adjacency[source][target] = adjacency[target][source] = 1 + joint
        linked += 1
        coactivated += int(joint > 0)
    return adjacency, linked, coactivated


def _connected_source_components(adjacency: dict):
    pending = set(adjacency)
    while pending:
        start = min(pending)
        pending.remove(start)
        reached, stack = [start], [start]
        while stack:
            current = stack.pop()
            new = sorted(set(adjacency[current]) & pending)
            pending.difference_update(new)
            reached.extend(new)
            stack.extend(new)
        if len(reached) > 1:
            yield reached


def _source_area(root: Path, path: str) -> str:
    from pathlib import PurePosixPath

    from anisguard.core.source_graph import _anisguard_area

    if root.name == "workspace-shield":
        area, _, parent, _ = _anisguard_area(path)
        return parent or area
    parts = PurePosixPath(path).parts
    if len(parts) > 1:
        return parts[0]
    return PurePosixPath(path).suffix.lstrip(".") or "root"


def _rank_source_components(adjacency, nodes, root, selected, active_path):
    order = {identifier: position for position, identifier in enumerate(nodes.values())}
    selected = set(selected)
    winner, weight = {}, ()
    for component in _connected_source_components(adjacency):
        communities = {}
        for key in sorted(
            component,
            key=lambda item: (-sum(adjacency[item].values()), order[nodes[item]]),
        ):
            communities.setdefault(_source_area(root, key[0]), []).append(key)
        if len(communities) < 2:
            continue
        rank = (
            any(key[0] == active_path for key in component),
            sum(nodes[key] in selected for key in component),
            len(communities),
            -min(order[nodes[key]] for key in component),
        )
        if rank > weight:
            winner, weight = communities, rank
    return winner


def pack_source_communities(
    root: Path,
    candidates: list[dict],
    relations: list[dict],
    observed: list,
    selected: list[str],
    preserved: list[str],
    active_path: str | None,
    maximum: int,
) -> tuple[list[str], dict]:
    """Allocate source windows across connected architectural layers."""
    nodes = _active_source_nodes(candidates, root)
    adjacency, edges, coactivated = _source_adjacency(nodes, relations, observed)
    communities = _rank_source_components(adjacency, nodes, root, selected, active_path)
    chosen = []
    for area, paths in list(communities.items())[:4]:
        representative = next(
            (nodes[key] for key in paths if nodes[key] in preserved), nodes[paths[0]]
        )
        chosen.append(
            {
                "area": area,
                "paths": sorted({key[0] for key in paths}),
                "representative": representative,
            }
        )
    if not chosen:
        return selected, {
            "status": "no_verified_cross_layer_component",
            "verified_relationships": edges,
        }
    packed = list(
        dict.fromkeys(
            [
                *preserved,
                *(row["representative"] for row in chosen),
                *selected,
            ]
        )
    )[:maximum]
    return packed, {
        "status": "selected",
        "strategy": "verified_connected_components_by_architectural_area",
        "verified_relationships": edges,
        "coactivated_relationships": coactivated,
        "communities": chosen,
    }
