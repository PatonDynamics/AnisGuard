"""Bounded categorical sum/product circuits for AnisGuard tier routing and retrieval.

Compilation fits an empirical mixture of independent categorical products. A
missing training value is explicitly uniform over that variable's observed
domain; a missing query observation is marginalized. ``smoothing`` is total
uniform prior mass, not pseudocount mass per exponentially many assignments.
Snapshots are JSON data with content hashes, not mutable caches. Inference never
fits and validates the snapshot and its dependency identities before using it.

Hybridized live role in AnisGuard:
- Compiles real observed turn/commit/edit outcomes into a content-addressed
  categorical DAG at ``.agents/working/compiled-tier-circuit-v1.json``.
- At query time, computes exact conditional posteriors over the 5 live retrieval
  surface demands (core invariants, episodic/playbooks, archival/cold, global
  tiers, and live source + AST graph) to dynamically allocate per-tier byte
  budgets inside ``shield_config.json`` caps — used internally for retrieval
  routing, never injected as prompt handcuffs.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any

from anisguard.controller.context_controller_policy import PolicyError
from context_controller_contract import reject_labels

SCHEMA_VERSION = 1
ALGORITHM_VERSION = "categorical-mixture-dag-v1"
MAX_NODES = 20000
MAX_ROWS = 4096
MAX_VARIABLES = 32
MAX_CATEGORIES = 64
MAX_STATE_BYTES = 8 * 1024 * 1024


class MethodError(PolicyError):
    """Invalid input, stale dependency, or exhausted explicit work allowance."""


class WorkBudget:
    """Shared operation counter and optional absolute monotonic deadline."""

    def __init__(self, max_operations: int = 2_000_000, deadline: float | None = None):
        if (
            isinstance(max_operations, bool)
            or not isinstance(max_operations, int)
            or not 0 <= max_operations <= 50_000_000
        ):
            raise MethodError("max_operations must be an integer in [0, 50_000_000]")
        if deadline is not None and (
            isinstance(deadline, bool)
            or not isinstance(deadline, (int, float))
            or not math.isfinite(deadline)
        ):
            raise MethodError("deadline must be an absolute finite monotonic time")
        self.limit = max_operations
        self.deadline = deadline
        self.used = 0

    def charge(self, count: int = 1) -> None:
        if (
            isinstance(count, bool)
            or not isinstance(count, int)
            or not 0 <= count <= 50_000_000
        ):
            raise MethodError("operation charge must be an integer in [0, 50_000_000]")
        if self.deadline is not None and time.monotonic() >= self.deadline:
            raise MethodError("method deadline exceeded")
        if self.used + count > self.limit:
            raise MethodError("method operation budget exhausted")
        self.used += count


class CircuitError(MethodError):
    """Invalid circuit, invalidated dependency, or bounded input failure."""


def _json(value: Any) -> bytes:
    try:
        encoded = json.dumps(
            value,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    except (TypeError, ValueError, RecursionError) as exc:
        raise CircuitError("circuit requires finite bounded JSON") from exc
    if len(encoded) > MAX_STATE_BYTES:
        raise CircuitError("circuit state byte cap exceeded")
    return encoded


def _digest(value: Any) -> str:
    return hashlib.sha256(_json(value)).hexdigest()


def _name(value: Any) -> str:
    if not isinstance(value, str) or not value or len(value) > 256 or "\0" in value:
        raise CircuitError("bounded nonempty categorical string required")
    return value


def _scope(value: Any) -> str:
    if not isinstance(value, str) or len(value) > 4096 or not Path(value).is_absolute():
        raise CircuitError("exact absolute repository scope required")
    if ".." in Path(value).parts:
        raise CircuitError("repository scope traversal rejected")
    return value


def _integer(value: Any, low: int, high: int) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not low <= value <= high
    ):
        raise CircuitError("circuit integer bound violated")
    return value


def _number(value: Any, low: float = 0, high: float = 1) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or not low <= value <= high
    ):
        raise CircuitError("finite circuit probability/parameter required")
    return float(value)


def compile_circuit(
    rows: list[dict],
    variables: list[str] | None = None,
    *,
    repo_scope: str,
    domains: dict[str, list[str]] | None = None,
    max_nodes: int = MAX_NODES,
    smoothing: float = 0.0,
    data_version: str | None = None,
    budget: WorkBudget | None = None,
) -> dict:
    """Compile a normalized, decomposable and smooth DAG from categorical rows.

    Each row has equal mass. Duplicate rows share one product with aggregated
    weight. Only bounded string categories and ``None`` (missing) are accepted.
    ``data_version`` binds preparation to the caller's external data revision.
    Explicit ``domains`` may include known categories absent from the examples.
    Zero examples require explicit domains and positive uniform prior mass and
    are marked as an untrained prior, never as learned owner behavior.
    """
    budget = budget or WorkBudget(50_000_000)
    budget.charge()
    scope = _scope(repo_scope)
    maximum = _integer(max_nodes, 1, MAX_NODES)
    prior = _number(smoothing, 0, 1_000_000)
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise CircuitError("at most 4096 circuit rows required")
    variables = _validate_circuit_rows(rows, variables, domains, prior, budget)
    declared = domains
    domains = _compile_circuit_domains(variables, rows, declared, budget)
    nodes, root = _compile_circuit_nodes(
        rows, variables, domains, maximum, prior, budget
    )
    snapshot = {
        "schema_version": SCHEMA_VERSION,
        "algorithm_version": ALGORITHM_VERSION,
        "repo_scope": scope,
        "domains": domains,
        "nodes": nodes,
        "root": root,
        "training_rows": len(rows),
        "observed_rows": len(rows),
        "training_qualification": (
            "empirical_rows_unqualified" if rows else "untrained_uniform_prior"
        ),
        "quality_qualified": False,
        "smoothing": prior,
        "data_version": _name(data_version) if data_version is not None else None,
        "training_sha256": _digest(sorted((_json(row).decode() for row in rows))),
        "missing_training_value": "uniform_over_observed_domain",
    }
    snapshot["version"] = _digest(snapshot)
    validate_circuit(snapshot, repo_scope=scope, budget=budget)
    return snapshot


def _validate_circuit_rows(rows, variables, declared, prior, budget):
    if declared is not None and (
        not isinstance(declared, dict) or not 1 <= len(declared) <= MAX_VARIABLES
    ):
        raise CircuitError("bounded declared domain mapping required")
    if not rows and (declared is None or prior <= 0):
        raise CircuitError("zero rows require declared domains and positive prior")
    _validate_training_rows(rows, budget)
    if variables is None:
        variables = sorted({name for row in rows for name in row} | set(declared or {}))
    if (
        not isinstance(variables, list)
        or not 1 <= len(variables) <= MAX_VARIABLES
        or any(not isinstance(name, str) for name in variables)
        or len(set(variables)) != len(variables)
    ):
        raise CircuitError("one to 32 unique circuit variables required")
    variables = sorted(_name(name) for name in variables)
    if any(set(row) - set(variables) for row in rows):
        raise CircuitError("row includes undeclared variable")
    if declared is not None and set(declared) != set(variables):
        raise CircuitError("declared domains must cover exactly the variables")
    return variables


def _validate_training_rows(rows, budget):
    for row in rows:
        budget.charge()
        if not isinstance(row, dict) or len(row) > MAX_VARIABLES:
            raise CircuitError("bounded categorical row required")
        reject_labels(row)
        for name, value in row.items():
            _name(name)
            if value is not None:
                _name(value)


def _compile_circuit_domains(variables, rows, declared, budget):
    domains = {}
    for name in variables:
        budget.charge(len(rows))
        observed = {row[name] for row in rows if row.get(name) is not None}
        if declared is not None:
            domain = declared[name]
            if (
                not isinstance(domain, list)
                or len(domain) > MAX_CATEGORIES
                or any(not isinstance(category, str) for category in domain)
                or len(set(domain)) != len(domain)
            ):
                raise CircuitError("invalid declared categorical domain")
            for category in domain:
                _name(category)
            if observed - set(domain):
                raise CircuitError("declared domain omits observed category")
            domain = sorted(domain)
        else:
            domain = sorted(observed)
        if not 1 <= len(domain) <= MAX_CATEGORIES:
            raise CircuitError("each variable needs one to 64 categories")
        domains[name] = domain
    return domains


def _compile_circuit_nodes(rows, variables, domains, maximum, prior, budget):
    counts = Counter(tuple(row.get(name) for name in variables) for row in rows)
    nodes: list[dict] = []
    interned: dict[str, int] = {}

    def add(node: dict) -> int:
        budget.charge()
        key = _json(node).decode()
        if key in interned:
            return interned[key]
        if len(nodes) >= maximum:
            raise CircuitError("circuit node budget exhausted")
        interned[key] = len(nodes)
        nodes.append(node)
        return len(nodes) - 1

    def product(values: tuple) -> int:
        children = []
        for name, value in zip(variables, values):
            domain = domains[name]
            probabilities = (
                [1 / len(domain)] * len(domain)
                if value is None
                else [float(category == value) for category in domain]
            )
            children.append(
                add(
                    {
                        "kind": "categorical",
                        "variable": name,
                        "probabilities": probabilities,
                    }
                )
            )
        return add({"kind": "product", "children": children})

    total = len(rows) + prior
    children, weights = [], []
    # Canonical ordering makes identical training multisets compile identically.
    for values, count in sorted(counts.items(), key=lambda pair: _json(pair[0])):
        children.append(product(values))
        weights.append(count / total)
    if prior:
        uniform = product(tuple(None for _ in variables))
        if uniform in children:
            weights[children.index(uniform)] += prior / total
        else:
            children.append(uniform)
            weights.append(prior / total)
    root = add({"kind": "sum", "children": children, "weights": weights})
    return nodes, root


def validate_circuit(
    snapshot: dict,
    *,
    repo_scope: str,
    budget: WorkBudget | None = None,
    expected_version: str | None = None,
    expected_data_version: str | None = None,
) -> dict:
    """Validate hashes and normalized/decomposable/smooth topology on restore."""
    budget = budget or WorkBudget()
    budget.charge()
    scope = _scope(repo_scope)
    if not isinstance(snapshot, dict) or len(snapshot) > 20:
        raise CircuitError("invalid circuit snapshot")
    if snapshot.get("repo_scope") != scope:
        raise CircuitError("foreign circuit repository scope")
    if (
        snapshot.get("schema_version") != SCHEMA_VERSION
        or snapshot.get("algorithm_version") != ALGORITHM_VERSION
    ):
        raise CircuitError("unsupported circuit schema/algorithm version")
    nodes, domains = snapshot.get("nodes"), snapshot.get("domains")
    if (
        not isinstance(nodes, list)
        or not 1 <= len(nodes) <= MAX_NODES
        or not isinstance(domains, dict)
        or not 1 <= len(domains) <= MAX_VARIABLES
    ):
        raise CircuitError("circuit state bounds violated")
    _validate_circuit_domains(domains)
    scopes = _validated_circuit_scopes(nodes, domains, budget)
    root = _integer(snapshot.get("root"), 0, len(nodes) - 1)
    if scopes[root] != set(domains):
        raise CircuitError("circuit root must cover all variables")
    _validate_circuit_training_identity(snapshot)
    encoded = _json({k: v for k, v in snapshot.items() if k != "version"})
    budget.charge(max(1, len(encoded) // 64))
    if hashlib.sha256(encoded).hexdigest() != snapshot.get("version"):
        raise CircuitError("circuit snapshot hash mismatch")
    if expected_version is not None and snapshot["version"] != expected_version:
        raise CircuitError("circuit version invalidated")
    if (
        expected_data_version is not None
        and snapshot.get("data_version") != expected_data_version
    ):
        raise CircuitError("circuit data dependency invalidated")
    return {
        "version": snapshot["version"],
        "nodes": len(nodes),
        "variables": len(domains),
        "state_bytes": len(encoded),
    }


def _validate_circuit_domains(domains):
    for name, domain in domains.items():
        _name(name)
        if (
            not isinstance(domain, list)
            or not 1 <= len(domain) <= MAX_CATEGORIES
            or any(not isinstance(category, str) for category in domain)
            or len(set(domain)) != len(domain)
        ):
            raise CircuitError("invalid circuit domain")
        for category in domain:
            _name(category)


def _validated_circuit_scopes(nodes, domains, budget):
    scopes: list[set[str]] = []
    for index, node in enumerate(nodes):
        budget.charge()
        if not isinstance(node, dict) or len(node) > 4:
            raise CircuitError("invalid circuit node")
        kind = node.get("kind")
        if kind == "categorical":
            scopes.append(_categorical_leaf_scope(node, domains, budget))
            continue
        scopes.append(_internal_circuit_scope(node, kind, index, scopes, budget))
    return scopes


def _categorical_leaf_scope(node, domains, budget):
    name = node.get("variable")
    probabilities = node.get("probabilities")
    if (
        not isinstance(name, str)
        or name not in domains
        or not isinstance(probabilities, list)
        or len(probabilities) != len(domains[name])
    ):
        raise CircuitError("invalid categorical leaf")
    budget.charge(len(probabilities))
    if not math.isclose(sum(_number(p) for p in probabilities), 1, abs_tol=1e-10):
        raise CircuitError("categorical leaf must normalize")
    return {name}


def _internal_circuit_scope(node, kind, index, scopes, budget):
    children = node.get("children")
    if (
        kind not in {"sum", "product"}
        or not isinstance(children, list)
        or not 1 <= len(children) <= MAX_ROWS + 1
    ):
        raise CircuitError("invalid internal circuit node")
    budget.charge(len(children))
    for child in children:
        _integer(child, 0, index - 1)
    child_scopes = [scopes[child] for child in children]
    if kind == "sum":
        weights = node.get("weights")
        if (
            not isinstance(weights, list)
            or len(weights) != len(children)
            or not math.isclose(sum(_number(p) for p in weights), 1, abs_tol=1e-10)
        ):
            raise CircuitError("sum weights must normalize")
        if any(item != child_scopes[0] for item in child_scopes):
            raise CircuitError("sum children must have equal variable scopes")
        return set(child_scopes[0])
    scope_union: set[str] = set()
    for item in child_scopes:
        if scope_union.intersection(item):
            raise CircuitError("product children must have disjoint scopes")
        scope_union.update(item)
    return scope_union


def _validate_circuit_training_identity(snapshot):
    _integer(snapshot.get("training_rows"), 0, MAX_ROWS)
    if snapshot.get("observed_rows") != snapshot["training_rows"]:
        raise CircuitError("circuit observed row count mismatch")
    qualification = (
        "empirical_rows_unqualified"
        if snapshot["training_rows"]
        else "untrained_uniform_prior"
    )
    if (
        snapshot.get("training_qualification") != qualification
        or snapshot.get("quality_qualified") is not False
    ):
        raise CircuitError("circuit qualification mismatch")
    _number(snapshot.get("smoothing"), 0, 1_000_000)
    if not snapshot["training_rows"] and snapshot["smoothing"] <= 0:
        raise CircuitError("untrained circuit requires positive prior")
    if snapshot.get("data_version") is not None:
        _name(snapshot["data_version"])
    training_hash = snapshot.get("training_sha256")
    if (
        not isinstance(training_hash, str)
        or len(training_hash) != 64
        or any(character not in "0123456789abcdef" for character in training_hash)
    ):
        raise CircuitError("invalid circuit training identity")


def query_circuit(
    snapshot: dict,
    evidence: dict,
    targets: list[str] | None = None,
    *,
    repo_scope: str,
    budget: WorkBudget | None = None,
    expected_version: str | None = None,
    expected_data_version: str | None = None,
) -> dict:
    """Compute exact univariate conditional marginals using the compiled DAG.

    ``None`` evidence is unobserved. An unknown *category* has probability zero.
    Impossible evidence returns no posterior; it is never silently smoothed.
    One forward and one reverse derivative pass supply all target marginals.
    One shared budget covers validation and both passes.
    """
    began = time.perf_counter()
    budget = budget or WorkBudget()
    used = budget.used
    validate_circuit(
        snapshot,
        repo_scope=repo_scope,
        budget=budget,
        expected_version=expected_version,
        expected_data_version=expected_data_version,
    )
    domains = snapshot["domains"]
    if not isinstance(evidence, dict) or len(evidence) > MAX_VARIABLES:
        raise CircuitError("bounded circuit evidence required")
    reject_labels(evidence)
    if set(evidence) - set(domains):
        raise CircuitError("unknown circuit evidence variable")
    observed = {
        name: _name(value) for name, value in evidence.items() if value is not None
    }
    if targets is None:
        targets = list(domains)
    if (
        not isinstance(targets, list)
        or len(targets) > MAX_VARIABLES
        or any(not isinstance(name, str) or name not in domains for name in targets)
        or len(set(targets)) != len(targets)
    ):
        raise CircuitError("unique declared circuit targets required")

    nodes = snapshot["nodes"]
    values = _circuit_forward_values(nodes, domains, observed, budget)
    mass = values[snapshot["root"]]
    probabilities: dict[str, dict[str, float]] = {}
    if mass > 0:
        totals = _circuit_reverse_totals(
            nodes, snapshot["root"], values, targets, domains, observed, budget
        )
        probabilities = _circuit_normalized_posteriors(
            targets, observed, domains, totals
        )
    return {
        "status": "ok" if mass > 0 else "impossible_evidence",
        "probabilities": probabilities,
        "evidence_probability": mass,
        "version": snapshot["version"],
        "data_version": snapshot["data_version"],
        "observed_rows": snapshot["observed_rows"],
        "training_qualification": snapshot["training_qualification"],
        "cost": {
            "operations": budget.used - used,
            "ms": (time.perf_counter() - began) * 1000,
        },
    }


def _circuit_forward_values(nodes, domains, observed, budget):
    values: list[float] = []
    for node in nodes:
        budget.charge()
        kind = node["kind"]
        if kind == "categorical":
            name = node["variable"]
            category = observed.get(name)
            if category is None:
                value = 1.0
            elif category not in domains[name]:
                value = 0.0
            else:
                value = node["probabilities"][domains[name].index(category)]
        elif kind == "product":
            budget.charge(len(node["children"]))
            value = math.prod(values[child] for child in node["children"])
        else:
            budget.charge(len(node["children"]))
            value = math.fsum(
                weight * values[child]
                for child, weight in zip(node["children"], node["weights"])
            )
        values.append(value)
    return values


def _circuit_reverse_totals(nodes, root, values, targets, domains, observed, budget):
    derivatives = [0.0] * len(nodes)
    derivatives[root] = 1.0
    totals = {
        name: [0.0] * len(domains[name]) for name in targets if name not in observed
    }
    for index in reversed(range(len(nodes))):
        budget.charge()
        node, derivative = nodes[index], derivatives[index]
        if derivative == 0:
            continue
        if node["kind"] == "categorical":
            if node["variable"] in totals:
                accumulator = totals[node["variable"]]
                budget.charge(len(accumulator))
                for category, probability in enumerate(node["probabilities"]):
                    accumulator[category] += derivative * probability
        elif node["kind"] == "sum":
            budget.charge(len(node["children"]))
            for child, weight in zip(node["children"], node["weights"]):
                derivatives[child] += derivative * weight
        else:
            _propagate_circuit_product(
                node["children"], values, derivatives, derivative, budget
            )
    return totals


def _propagate_circuit_product(children, values, derivatives, derivative, budget):
    budget.charge(2 * len(children))
    zeros = sum(values[child] == 0 for child in children)
    nonzero_product = math.prod(
        values[child] for child in children if values[child] != 0
    )
    for child in children:
        if zeros == 0:
            factor = nonzero_product / values[child]
        elif zeros == 1 and values[child] == 0:
            factor = nonzero_product
        else:
            factor = 0.0
        derivatives[child] += derivative * factor


def _circuit_normalized_posteriors(targets, observed, domains, totals):
    probabilities = {}
    for name in targets:
        posterior = (
            {category: float(category == observed[name]) for category in domains[name]}
            if name in observed
            else dict(zip(domains[name], totals[name]))
        )
        norm = math.fsum(posterior.values())
        if norm <= 0 or not math.isfinite(norm):
            raise CircuitError("nonfinite conditional circuit result")
        probabilities[name] = {key: value / norm for key, value in posterior.items()}
    return probabilities


# ---------------------------------------------------------------------------
# Live AnisGuard Multi-Tier Retrieval Circuit Hybridization
# ---------------------------------------------------------------------------

TIER_CIRCUIT_FILENAME = "compiled-tier-circuit-v1.json"
TIER_CIRCUIT_ROWS_FILENAME = "tier-circuit-rows-v1.jsonl"
TIER_CIRCUIT_DATA_VERSION = "anisguard-tier-circuit-v1"

TIER_CIRCUIT_TARGETS: tuple[str, ...] = (
    "need_core",
    "need_episodic_playbook",
    "need_archival_cold",
    "need_global_tier",
    "need_source_ast",
)

TIER_CIRCUIT_DOMAINS: dict[str, list[str]] = {
    "intent_gear": [
        "architecture_design",
        "bug_investigation",
        "code_edit",
        "general",
        "historical_recall",
        "planning",
        "verification",
    ],
    "code_cue": ["no", "yes"],
    "history_cue": ["no", "yes"],
    "global_cue": ["no", "yes"],
    "decision_cue": ["no", "yes"],
    "need_core": ["high", "low"],
    "need_episodic_playbook": ["high", "low"],
    "need_archival_cold": ["high", "low"],
    "need_global_tier": ["high", "low"],
    "need_source_ast": ["high", "low"],
}

_GEAR_CANONICAL_MAP = {
    "architecture_design": "architecture_design",
    "design": "architecture_design",
    "bug_investigation": "bug_investigation",
    "deep_audit": "bug_investigation",
    "debug": "bug_investigation",
    "code_edit": "code_edit",
    "surgical_edit": "code_edit",
    "surgical_fix": "code_edit",
    "deep_build": "code_edit",
    "implementation": "code_edit",
    "historical_recall": "historical_recall",
    "planning": "planning",
    "question_or_audit": "verification",
    "verification": "verification",
    "verify": "verification",
    "general": "general",
    "casual": "general",
    "pause_or_ack": "general",
}

_CODE_CUE_RE = re.compile(
    r"(?:[a-z0-9_.-]+\.(?:py|cpp|hpp|h|c|ts|tsx|js|mjs|ps1|sh|json|sql|md)\b|"
    r"[a-z]+_[a-z0-9_]+|\b(?:fix|bug|error|crash|compile|build|refactor|test|pytest|"
    r"function|class|module|hook|index|ranker|sqlite|hela|pdgd|gem-core|server\.py|"
    r"server\.ps1|turn_router|adaptive_lod|cold_archive|circuit)\b)",
    re.IGNORECASE | re.ASCII,
)
_HISTORY_CUE_RE = re.compile(
    r"\b(?:earlier|previously|history|historical|archive|archived|cold\s+store|"
    r"before\s+(?:compact|compaction|the\s+(?:refactor|migration|rewrite|change|upgrade)|"
    r"we\s+(?:changed|switched|moved|removed))|"
    r"october|november|september|last\s+(?:week|month)|rollback|revert|why\s+did\s+we|"
    r"what\s+prompted|removed\s+in|deleted\s+in|original\s+design|previous\s+version)\b",
    re.IGNORECASE | re.ASCII,
)
_GLOBAL_CUE_RE = re.compile(
    r"\b(?:global|workstation|machine|fleet|cross-repo|cross\s+repo|super-?pleb|"
    r"plebalt|windows|win11|vm|mingw|powershell|plugin|mcp_config|antigravity|"
    r"codex|claude|neutral\s+bench|public\s+release|installer|daemon)\b",
    re.IGNORECASE | re.ASCII,
)
_DECISION_CUE_RE = re.compile(
    r"\b(?:architecture|design|contract|invariant|policy|rule|playbook|pattern|"
    r"root\s+cause|why|decision|tradeoff|guardrail|hybrid|pipeline|tier|budget|"
    r"learning|algorithm|rag|compiler)\b",
    re.IGNORECASE | re.ASCII,
)


def _infer_gear_from_prompt(prompt: str) -> str:
    lower = (prompt or "").lower()
    if _HISTORY_CUE_RE.search(lower):
        return "historical_recall"
    if re.search(
        r"\b(?:verify|pytest|smoke|gate|audit|check|benchmark|replay)\b",
        lower,
        re.ASCII,
    ):
        return "verification"
    if re.search(
        r"\b(?:bug|error|fail|crash|broken|bleed|leak|ghost|debug|diagnos(?:e|is|tic|tics)?)\b",
        lower,
        re.ASCII,
    ):
        return "bug_investigation"
    if re.search(
        r"\b(?:plan|roadmap|seam|milestone|checklist|design|architect(?:ure|ural)?)\b",
        lower,
        re.ASCII,
    ):
        return "architecture_design" if _DECISION_CUE_RE.search(lower) else "planning"
    if re.search(
        r"\b(?:edit|fix|implement|wire|restore|add|update|build|refactor|prune)\b",
        lower,
        re.ASCII,
    ):
        return "code_edit"
    return "general"


def extract_tier_evidence(prompt: str, gear: str | None = None) -> dict[str, str]:
    """Extract bounded categorical prompt cues for exact DAG inference."""
    text = prompt or ""
    raw_gear = (gear or "").strip().lower()
    canonical_gear = _GEAR_CANONICAL_MAP.get(raw_gear) or _infer_gear_from_prompt(text)
    if canonical_gear not in TIER_CIRCUIT_DOMAINS["intent_gear"]:
        canonical_gear = "general"
    return {
        "intent_gear": canonical_gear,
        "code_cue": "yes" if _CODE_CUE_RE.search(text) else "no",
        "history_cue": "yes" if _HISTORY_CUE_RE.search(text) else "no",
        "global_cue": "yes" if _GLOBAL_CUE_RE.search(text) else "no",
        "decision_cue": "yes" if _DECISION_CUE_RE.search(text) else "no",
    }


def classify_touched_paths_to_tiers(
    touched_paths: list[str], prompt: str = ""
) -> dict[str, str]:
    """Map real observed edited/read/committed paths into categorical tier demand labels."""
    need_core = "low"
    need_episodic = "low"
    need_archival = "low"
    need_global = "low"
    need_source = "low"

    for raw in touched_paths:
        rel = str(raw).replace("\\", "/").strip().lower().lstrip("./")
        if not rel:
            continue
        if any(
            marker in rel
            for marker in (
                "core_memory.md",
                "project_genesis.md",
                "agents.md",
                "shield_config.json",
                "contract",
                "global_context_contract",
            )
        ):
            need_core = "high"
        if any(
            marker in rel
            for marker in (
                "episodic_memory.md",
                "project_patterns.md",
                "adaptive_lod.py",
                "turn_router.py",
                "hela_graph.py",
                "unified_learning",
                "work_journal.md",
                "context_controller",
            )
        ):
            need_episodic = "high"
        if any(
            marker in rel
            for marker in (
                "archival_memory.md",
                "cold_archive",
                "historical",
                "migration",
                "recovery",
                "conversation_insights",
                "conversation-insights",
                "conversation_history",
            )
        ):
            need_archival = "high"
        if any(
            marker in rel
            for marker in (
                "global_core.md",
                "global_episodic.md",
                "global_archival.md",
                "global_context",
                "global_tier_useful",
                "peer_peek_useful",
                "server.ps1",
                "windows",
                "installer",
                "install_plugin",
                "connect_anisguard",
                "package_release",
                "runtime_registration",
                "super-pleb",
                "mcp_config",
                "hooks.json",
            )
        ):
            need_global = "high"
        if rel.endswith(
            (".py", ".cpp", ".hpp", ".h", ".c", ".ts", ".tsx", ".js", ".ps1", ".sh")
        ):
            need_source = "high"

    # Respect explicit history cue when archival/episodic records were consulted
    if _HISTORY_CUE_RE.search(prompt or "") and need_archival == "low":
        if any(
            "memory" in str(p).lower() or "archive" in str(p).lower()
            for p in touched_paths
        ):
            need_archival = "high"

    return {
        "need_core": need_core,
        "need_episodic_playbook": need_episodic,
        "need_archival_cold": need_archival,
        "need_global_tier": need_global,
        "need_source_ast": need_source,
    }


def compile_tier_routing_circuit(
    repo_scope: str | Path,
    rows: list[dict[str, str]],
    *,
    smoothing: float = 1.0,
    data_version: str = TIER_CIRCUIT_DATA_VERSION,
) -> dict[str, Any]:
    """Compile a validated AnisGuard multi-tier routing DAG snapshot."""
    scope = str(Path(repo_scope).resolve())
    bounded_rows = rows[-MAX_ROWS:] if len(rows) > MAX_ROWS else list(rows)
    eff_smoothing = max(float(smoothing), 1.0 if not bounded_rows else 0.25)
    return compile_circuit(
        bounded_rows,
        list(TIER_CIRCUIT_DOMAINS),
        repo_scope=scope,
        domains=TIER_CIRCUIT_DOMAINS,
        smoothing=eff_smoothing,
        data_version=data_version,
    )


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError as exc:
            sys.stderr.write(
                f"[context_controller_circuit] cleanup unlink failed: {exc}\n"
            )
        raise


def tier_circuit_path(repo_scope: str | Path) -> Path:
    return Path(repo_scope).resolve() / ".agents" / "working" / TIER_CIRCUIT_FILENAME


def tier_circuit_rows_path(repo_scope: str | Path) -> Path:
    return (
        Path(repo_scope).resolve() / ".agents" / "working" / TIER_CIRCUIT_ROWS_FILENAME
    )


def _parse_valid_tier_row(line: str) -> dict[str, str] | None:
    stripped = line.strip()
    if not stripped:
        return None
    try:
        obj = json.loads(stripped)
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict) or not set(obj).issubset(TIER_CIRCUIT_DOMAINS):
        return None
    clean: dict[str, str] = {}
    for k, v in obj.items():
        if v is None:
            continue
        if not isinstance(v, str) or v not in TIER_CIRCUIT_DOMAINS[k]:
            return None
        clean[k] = v
    return clean or None


def load_tier_circuit_rows(repo_scope: str | Path) -> list[dict[str, str]]:
    """Read bounded observed tier-routing training rows from disk."""
    rows_file = tier_circuit_rows_path(repo_scope)
    if not rows_file.is_file() or rows_file.is_symlink():
        return []
    try:
        raw = rows_file.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        sys.stderr.write(
            f"[context_controller_circuit] could not read {rows_file}: {exc}\n"
        )
        return []
    rows = [row for ln in raw.splitlines() if (row := _parse_valid_tier_row(ln))]
    return rows[-MAX_ROWS:]


_CIRCUIT_LOAD_CACHE: dict[str, tuple[int, int, dict[str, Any]]] = {}


def _circuit_lock_path(repo_scope: str | Path) -> Path:
    return tier_circuit_path(repo_scope).with_name(".compiled-tier-circuit.lock")


def _circuit_lock(repo_scope: str | Path):
    from anisguard.core import token_budget as _tb

    return _tb.advisory_file_lock(_circuit_lock_path(repo_scope))


def save_tier_circuit(
    repo_scope: str | Path,
    snapshot: dict[str, Any],
    rows: list[dict[str, str]] | None = None,
) -> Path:
    """Persist validated compiled tier circuit snapshot (and optional rows) atomically."""
    scope = str(Path(repo_scope).resolve())
    validate_circuit(snapshot, repo_scope=scope)
    out_path = tier_circuit_path(scope)
    with _circuit_lock(scope):
        _atomic_write_text(
            out_path,
            json.dumps(snapshot, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        )
        if rows is not None:
            r_path = tier_circuit_rows_path(scope)
            bounded = rows[-MAX_ROWS:]
            payload = "\n".join(
                json.dumps(r, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                for r in bounded
            )
            _atomic_write_text(r_path, (payload + "\n") if payload else "")
        _CIRCUIT_LOAD_CACHE.pop(str(out_path), None)
    return out_path


def load_tier_circuit(repo_scope: str | Path) -> dict[str, Any] | None:
    """Load and cryptographically validate the compiled tier circuit from disk."""
    scope = str(Path(repo_scope).resolve())
    path = tier_circuit_path(scope)
    if not path.is_file() or path.is_symlink():
        _CIRCUIT_LOAD_CACHE.pop(str(path), None)
        return None
    cache_key = str(path)
    try:
        st = path.stat()
        cached = _CIRCUIT_LOAD_CACHE.get(cache_key)
        if (
            cached is not None
            and cached[0] == st.st_mtime_ns
            and cached[1] == st.st_size
        ):
            return cached[2]
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        validate_circuit(snapshot, repo_scope=scope)
        if len(_CIRCUIT_LOAD_CACHE) >= 8:
            _CIRCUIT_LOAD_CACHE.clear()
        _CIRCUIT_LOAD_CACHE[cache_key] = (st.st_mtime_ns, st.st_size, snapshot)
        return snapshot
    except (OSError, json.JSONDecodeError, CircuitError, MethodError) as exc:
        sys.stderr.write(
            f"[context_controller_circuit] invalid tier circuit ignored: {exc}\n"
        )
        return None


def record_tier_outcome_row(
    repo_scope: str | Path,
    *,
    prompt: str,
    gear: str | None = None,
    touched_paths: list[str],
    recompile: bool = True,
) -> dict[str, Any]:
    """Record one real observed prompt->touched_paths outcome and recompile the DAG."""
    scope = str(Path(repo_scope).resolve())
    if not touched_paths:
        return {"recorded": False, "reason": "no_touched_paths"}
    ev = extract_tier_evidence(prompt, gear=gear)
    labels = classify_touched_paths_to_tiers(touched_paths, prompt=prompt)
    row = {**ev, **labels}
    out_path = tier_circuit_path(scope)
    r_path = tier_circuit_rows_path(scope)
    with _circuit_lock(scope):
        rows = load_tier_circuit_rows(scope)
        rows.append(row)
        rows = rows[-MAX_ROWS:]
        if recompile:
            snapshot = compile_tier_routing_circuit(scope, rows, smoothing=1.0)
            validate_circuit(snapshot, repo_scope=scope)
            _atomic_write_text(
                out_path,
                json.dumps(snapshot, indent=2, sort_keys=True, ensure_ascii=False)
                + "\n",
            )
            payload = "\n".join(
                json.dumps(r, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                for r in rows
            )
            _atomic_write_text(r_path, (payload + "\n") if payload else "")
            _CIRCUIT_LOAD_CACHE.pop(str(out_path), None)
            return {
                "recorded": True,
                "observed_rows": snapshot["observed_rows"],
                "version": snapshot["version"],
                "row": row,
            }
        payload = "\n".join(
            json.dumps(r, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            for r in rows
        )
        _atomic_write_text(r_path, payload + "\n")
    return {"recorded": True, "observed_rows": len(rows), "row": row}


def _blend_tier_posteriors(
    probs: dict[str, float], evidence: dict[str, str], observed_rows: int
) -> dict[str, float]:
    out = dict(probs)
    if observed_rows == 0:
        out["need_source_ast"] = 0.85 if evidence["code_cue"] == "yes" else 0.45
        out["need_episodic_playbook"] = (
            0.72 if evidence["decision_cue"] == "yes" else 0.50
        )
        out["need_archival_cold"] = 0.80 if evidence["history_cue"] == "yes" else 0.12
        out["need_global_tier"] = 0.78 if evidence["global_cue"] == "yes" else 0.15
        out["need_core"] = 0.75 if evidence["decision_cue"] == "yes" else 0.40
        return out
    if evidence["history_cue"] == "yes":
        out["need_archival_cold"] = max(out["need_archival_cold"], 0.60)
    if evidence["global_cue"] == "yes":
        out["need_global_tier"] = max(out["need_global_tier"], 0.55)
    if evidence["code_cue"] == "yes":
        out["need_source_ast"] = max(out["need_source_ast"], 0.65)
    return out


_CONVERSATION_HISTORY_CUE_RE = re.compile(
    r"\b(?:earlier\s+conversation|previous\s+conversation|last\s+conversation|"
    r"previous\s+chat|last\s+chat|earlier\s+chat|prior\s+session|we\s+discussed|"
    r"remember\s+when|before\s+compact|transcript|other\s+conversations?)\b",
    re.IGNORECASE,
)


def _allocate_tier_budgets(
    probs: dict[str, float],
    evidence: dict[str, str],
    *,
    budget: int,
    prompt: str,
    is_turn1: bool,
) -> tuple[dict[str, int], list[str], bool]:
    if is_turn1:
        share = (
            0.0
            if not (prompt and prompt.strip())
            else (0.38 if probs["need_source_ast"] >= 0.60 else 0.30)
        )
        native_total = int(budget * share)
        lod_budget = max(1024, budget - native_total)
    else:
        lod_budget, native_total = 0, budget
    want_global = probs["need_global_tier"] >= 0.50 or evidence["global_cue"] == "yes"
    want_pb = (
        probs["need_episodic_playbook"] >= 0.45 or evidence["decision_cue"] == "yes"
    )
    want_ast = probs["need_source_ast"] >= 0.45 or evidence["code_cue"] == "yes"
    want_cold = probs["need_archival_cold"] >= 0.55 and evidence["history_cue"] == "yes"
    want_conv = (not is_turn1) and (
        evidence["history_cue"] == "yes"
        or bool(_CONVERSATION_HISTORY_CUE_RE.search(prompt or ""))
    )
    g_b = (
        min(1200, max(320, int(native_total * 0.16)))
        if (want_global and native_total >= 1200)
        else 0
    )
    p_b = (
        min(1400, max(360, int(native_total * 0.18)))
        if (want_pb and native_total >= 1200)
        else 0
    )
    a_b = (
        min(1000, max(320, int(native_total * 0.14)))
        if (want_ast and native_total >= 1400)
        else 0
    )
    c_b = (
        min(1400, max(400, int(native_total * 0.14)))
        if (want_conv and native_total >= 1600)
        else 0
    )
    gem_b = max(0, native_total - g_b - p_b - a_b - c_b)
    tiers = [
        name
        for name, enabled in (
            ("lod_briefing", is_turn1),
            ("source_gem_core", gem_b >= 512),
            ("ast_relations", a_b > 0),
            ("episodic_playbooks", p_b > 0),
            ("global_tiers", g_b > 0),
            ("conversation_history", c_b > 0),
            ("archival_cold", want_cold),
        )
        if enabled
    ]
    return (
        {
            "total": budget,
            "lod_turn1": lod_budget,
            "native_total": native_total,
            "gem_core": gem_b,
            "ast_neighbors": a_b,
            "playbooks": p_b,
            "global_tiers": g_b,
            "conversation_history": c_b,
        },
        tiers,
        want_cold,
    )


def infer_tier_allocation(
    repo_scope: str | Path,
    prompt: str,
    *,
    gear: str | None = None,
    total_budget: int = 10_240,
    is_turn1: bool = False,
) -> dict[str, Any]:
    """Infer exact conditional tier probabilities and byte budgets via compiled DAG."""
    scope = str(Path(repo_scope).resolve())
    evidence = extract_tier_evidence(prompt, gear=gear)
    snapshot = load_tier_circuit(scope)
    loaded_from_disk = snapshot is not None
    if snapshot is None:
        snapshot = compile_tier_routing_circuit(scope, [], smoothing=2.0)
    res = query_circuit(
        snapshot, evidence, list(TIER_CIRCUIT_TARGETS), repo_scope=scope
    )
    raw_probs = {
        t: round(float((res.get("probabilities", {}).get(t) or {}).get("high", 0.5)), 4)
        for t in TIER_CIRCUIT_TARGETS
    }
    probs = _blend_tier_posteriors(raw_probs, evidence, snapshot["observed_rows"])
    budgets, active_tiers, want_cold = _allocate_tier_budgets(
        probs,
        evidence,
        budget=max(1024, int(total_budget)),
        prompt=prompt,
        is_turn1=is_turn1,
    )
    return {
        "status": res["status"],
        "loaded_from_disk": loaded_from_disk,
        "version": snapshot["version"],
        "observed_rows": snapshot["observed_rows"],
        "training_qualification": snapshot["training_qualification"],
        "evidence": evidence,
        "probabilities": probs,
        "active_tiers": active_tiers,
        "budgets": budgets,
        "allow_cold_archive": want_cold,
        "cost_ms": round(float(res["cost"]["ms"]), 3),
    }
