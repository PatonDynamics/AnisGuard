"""Independent finite-table oracle and hard boundaries for real circuit inference."""

import copy
import itertools
import json
import math
import random
import time
from collections import defaultdict
from pathlib import Path

import pytest

from anisguard.controller.context_controller_circuit import (
    CircuitError,
    MethodError,
    WorkBudget,
    compile_circuit,
    compile_tier_routing_circuit,
    infer_tier_allocation,
    load_tier_circuit,
    query_circuit,
    record_tier_outcome_row,
    save_tier_circuit,
    validate_circuit,
)
from context_controller_contract import ControllerError

SCOPE = str(Path(__file__).resolve().parents[1])


def table_oracle(rows, smoothing=0.0):
    """Build the full joint table directly from rows, without using DAG code."""
    names = sorted(set().union(*(set(row) for row in rows)))
    domains = {
        name: sorted({row[name] for row in rows if row.get(name) is not None})
        for name in names
    }
    table = defaultdict(float)
    for values in itertools.product(*(domains[name] for name in names)):
        assignment = dict(zip(names, values))
        for row in rows:
            mass = 1 / (len(rows) + smoothing)
            for name in names:
                if row.get(name) is None:
                    mass /= len(domains[name])
                elif row[name] != assignment[name]:
                    mass = 0
            table[values] += mass
        prior = smoothing / (len(rows) + smoothing)
        table[values] += prior / math.prod(len(domains[name]) for name in names)
    return names, domains, table


def assert_matches_enumeration(rows, smoothing=0.0):
    names, domains, table = table_oracle(rows, smoothing)
    snapshot = compile_circuit(rows, repo_scope=SCOPE, smoothing=smoothing)
    assert sum(table.values()) == pytest.approx(1)
    for values in itertools.product(
        *([None] + domains[name] + ["unseen"] for name in names)
    ):
        evidence = {
            name: value for name, value in zip(names, values) if value is not None
        }
        surviving = {
            assignment: mass
            for assignment, mass in table.items()
            if all(
                assignment[names.index(name)] == category
                for name, category in evidence.items()
            )
        }
        denominator = sum(surviving.values())
        result = query_circuit(snapshot, evidence, names, repo_scope=SCOPE)
        assert result["evidence_probability"] == pytest.approx(denominator, abs=1e-14)
        if denominator == 0:
            assert result["status"] == "impossible_evidence"
            assert result["probabilities"] == {}
            continue
        for name in names:
            expected = {
                category: sum(
                    mass
                    for assignment, mass in surviving.items()
                    if assignment[names.index(name)] == category
                )
                / denominator
                for category in domains[name]
            }
            assert result["probabilities"][name] == pytest.approx(expected, abs=1e-13)


@pytest.mark.parametrize("smoothing", [0, 0.25, 4])
def test_all_missing_partial_and_full_conditionals_against_independent_table(smoothing):
    rows = [
        {"depth": "thorough", "breadth": "narrow", "phase": "implementation"},
        {"depth": "thorough", "breadth": "narrow", "phase": "implementation"},
        {"depth": "brief", "breadth": "broad", "phase": "planning"},
        {"depth": "thorough", "breadth": None, "phase": "planning"},
    ]
    assert_matches_enumeration(rows, smoothing)


def test_random_small_models_against_independent_enumeration():
    rng = random.Random(9182)
    for _ in range(12):
        rows = [{"a": "0", "b": "0"}, {"a": "1", "b": "1"}]
        rows.extend(
            {name: rng.choice(["0", "1", None]) for name in ("a", "b")}
            for _ in range(6)
        )
        assert_matches_enumeration(rows, rng.choice([0, 0.3, 1]))


def test_empirical_dependencies_are_preserved_not_independent_marginals():
    rows = [{"a": "x", "b": "one"}, {"a": "y", "b": "two"}]
    snapshot = compile_circuit(rows, repo_scope=SCOPE)
    assert {node["kind"] for node in snapshot["nodes"]} == {
        "sum",
        "product",
        "categorical",
    }
    result = query_circuit(snapshot, {"a": "x"}, ["b"], repo_scope=SCOPE)
    assert result["probabilities"]["b"] == {"one": 1, "two": 0}
    assert query_circuit(snapshot, {"a": None}, ["b"], repo_scope=SCOPE)[
        "probabilities"
    ]["b"] == {"one": 0.5, "two": 0.5}


def test_deterministic_multiset_compile_json_restore_and_no_query_mutation():
    rows = [{"a": "x"}, {"a": "y"}, {"a": "x"}]
    model = compile_circuit(rows, repo_scope=SCOPE, data_version="source-1")
    assert (
        compile_circuit(list(reversed(rows)), repo_scope=SCOPE, data_version="source-1")
        == model
    )
    restored = json.loads(json.dumps(model))
    before = copy.deepcopy(restored)
    query_circuit(
        restored,
        {},
        repo_scope=SCOPE,
        expected_version=model["version"],
        expected_data_version="source-1",
    )
    assert restored == before
    assert (
        compile_circuit(rows + [{"a": "y"}], repo_scope=SCOPE)["version"]
        != model["version"]
    )


@pytest.mark.parametrize("change", ["weights", "scope", "schema", "topology"])
def test_restore_refuses_tamper(change):
    model = compile_circuit([{"a": "x"}, {"a": "y"}], repo_scope=SCOPE)
    if change == "weights":
        model["nodes"][-1]["weights"] = [0.2, 0.8]
    elif change == "scope":
        model["repo_scope"] = "/foreign"
    elif change == "schema":
        model["schema_version"] = 777
    else:
        model["nodes"][-1]["children"] = [model["root"]]
    with pytest.raises(CircuitError):
        validate_circuit(model, repo_scope=SCOPE)


def test_invalidated_external_data_and_snapshot_identity():
    model = compile_circuit([{"a": "x"}], repo_scope=SCOPE, data_version="index-1")
    with pytest.raises(CircuitError, match="invalidated"):
        query_circuit(model, {}, repo_scope=SCOPE, expected_data_version="index-2")
    with pytest.raises(CircuitError, match="invalidated"):
        query_circuit(model, {}, repo_scope=SCOPE, expected_version="old")


def test_compile_and_query_have_hard_shared_operation_deadline_and_node_limits():
    rows = [{"a": "x", "b": "y"}]
    with pytest.raises(CircuitError, match="node budget"):
        compile_circuit(rows, repo_scope=SCOPE, max_nodes=1)
    with pytest.raises(MethodError, match="budget"):
        compile_circuit(rows, repo_scope=SCOPE, budget=WorkBudget(0))
    model = compile_circuit(rows, repo_scope=SCOPE)
    with pytest.raises(MethodError, match="deadline"):
        query_circuit(
            model,
            {},
            repo_scope=SCOPE,
            budget=WorkBudget(deadline=time.monotonic() - 1),
        )
    budget = WorkBudget(10000)
    budget.charge(7)
    result = query_circuit(model, {}, repo_scope=SCOPE, budget=budget)
    assert result["cost"]["operations"] == budget.used - 7
    with pytest.raises(MethodError, match="budget"):
        query_circuit(model, {}, repo_scope=SCOPE, budget=WorkBudget(2))


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [{"a": None}],
        [{"a": True}],
        [{"a": 2}],
        [{"a": "x" * 257}],
        [{"a": "x"}] * 4097,
    ],
)
def test_invalid_and_unbounded_training_rows_are_rejected(rows):
    with pytest.raises(CircuitError):
        compile_circuit(rows, repo_scope=SCOPE)


def test_evaluation_labels_are_not_accepted_as_query_evidence():
    model = compile_circuit([{"a": "x"}], repo_scope=SCOPE)
    with pytest.raises(ControllerError):
        query_circuit(model, {"gold": {"a": "x"}}, repo_scope=SCOPE)


def test_declared_unseen_categories_and_uniform_prior_without_fabricated_rows():
    domains = {"phase": ["implementation", "planning"], "depth": ["brief", "thorough"]}
    trained = compile_circuit(
        [{"phase": "implementation", "depth": "thorough"}],
        repo_scope=SCOPE,
        domains=domains,
        smoothing=1,
    )
    # Direct enumeration: observed row has mass 1/2, each of four prior cells
    # has mass 1/8. Conditioning on planning leaves two equally likely cells.
    result = query_circuit(trained, {"phase": "planning"}, ["depth"], repo_scope=SCOPE)
    assert result["evidence_probability"] == pytest.approx(0.25)
    assert result["probabilities"]["depth"] == {"brief": 0.5, "thorough": 0.5}
    assert trained["observed_rows"] == 1
    prior = compile_circuit(
        [], list(domains), repo_scope=SCOPE, domains=domains, smoothing=2
    )
    result = query_circuit(prior, {"phase": "planning"}, ["depth"], repo_scope=SCOPE)
    assert result["evidence_probability"] == pytest.approx(0.5)
    assert result["probabilities"]["depth"] == {"brief": 0.5, "thorough": 0.5}
    assert prior["observed_rows"] == 0
    assert prior["training_qualification"] == "untrained_uniform_prior"
    assert prior["quality_qualified"] is False


@pytest.mark.parametrize(
    "domains",
    [{"a": ["y"]}, {"a": ["x", "x"]}, {"a": [True]}, {"a": []}, {"other": ["x"]}],
)
def test_invalid_or_observed_value_omitting_domain_declarations_rejected(domains):
    with pytest.raises(CircuitError):
        compile_circuit([{"a": "x"}], ["a"], domains=domains, repo_scope=SCOPE)


def test_structural_validation_detects_rehashed_overlapping_product_scopes():
    import hashlib

    model = compile_circuit([{"a": "x", "b": "y"}], repo_scope=SCOPE)
    product = next(node for node in model["nodes"] if node["kind"] == "product")
    product["children"][1] = product["children"][0]
    encoded = json.dumps(
        {key: value for key, value in model.items() if key != "version"},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()
    model["version"] = hashlib.sha256(encoded).hexdigest()
    with pytest.raises(CircuitError, match="disjoint scopes"):
        validate_circuit(model, repo_scope=SCOPE)


def test_tier_routing_circuit_trains_persists_and_differentiates_tiers(tmp_path: Path):
    repo = tmp_path.resolve()
    # Untrained prior works honestly with observed_rows=0
    cold_alloc = infer_tier_allocation(
        repo,
        "earlier in October why did we archive cold hooks in global windows config?",
        total_budget=10_000,
        is_turn1=False,
    )
    assert cold_alloc["observed_rows"] == 0
    assert cold_alloc["training_qualification"] == "untrained_uniform_prior"
    assert cold_alloc["allow_cold_archive"] is True
    assert cold_alloc["budgets"]["global_tiers"] > 0

    # Record real prompt -> touched_paths outcomes and verify compiled DAG updates posteriors
    for _ in range(4):
        record_tier_outcome_row(
            repo,
            prompt="fix bug in adaptive_lod.py and turn_router.py ranking",
            gear="code_edit",
            touched_paths=["adaptive_lod.py", "turn_router.py"],
        )
    for _ in range(4):
        record_tier_outcome_row(
            repo,
            prompt="sync windows server.ps1 and global fleet mcp_config.json",
            gear="code_edit",
            touched_paths=["server.ps1", "global_context.py"],
        )

    loaded = load_tier_circuit(repo)
    assert loaded is not None
    assert loaded["observed_rows"] == 8
    assert loaded["training_qualification"] == "empirical_rows_unqualified"

    code_alloc = infer_tier_allocation(
        repo,
        "fix bug in adaptive_lod.py ranking",
        gear="code_edit",
        total_budget=10_000,
        is_turn1=True,
    )
    assert code_alloc["loaded_from_disk"] is True
    assert code_alloc["observed_rows"] == 8
    assert code_alloc["budgets"]["lod_turn1"] > 0
    assert code_alloc["budgets"]["native_total"] > 0
    assert (
        code_alloc["budgets"]["lod_turn1"] + code_alloc["budgets"]["native_total"]
        <= 10_000
    )
    assert code_alloc["allow_cold_archive"] is False

    global_alloc = infer_tier_allocation(
        repo,
        "sync windows server.ps1 and global fleet mcp_config.json",
        gear="code_edit",
        total_budget=10_000,
        is_turn1=False,
    )
    assert (
        global_alloc["probabilities"]["need_global_tier"]
        > code_alloc["probabilities"]["need_global_tier"]
    )
    assert global_alloc["budgets"]["global_tiers"] > 0

    # Roundtrip explicit compile + save
    snap = compile_tier_routing_circuit(repo, [])
    save_tier_circuit(repo, snap)
    assert load_tier_circuit(repo)["version"] == snap["version"]
