"""Lean live request runtime for AnisGuard's bounded context controller.

Runs the active rules policy, explicit meaning resolution, focus-line anchoring,
and strict scope/budget accounting without disabled academic switchboard modules.
"""

from __future__ import annotations

import copy
import re
import time
from pathlib import Path
from typing import Any

from anisguard.controller.context_controller_policy import predict_requirements
from context_controller_contract import (
    REQUIREMENTS,
    ControllerError,
    digest,
    observation_refs,
)

FEATURE_SCHEMA_VERSION = "context-controller-cues-v1"


class WorkBudget:
    """Explicit operation & wall-clock allowance for request-local rules work."""

    def __init__(self, max_operations: int, deadline: float):
        self.max_operations = max(0, int(max_operations))
        self.deadline = float(deadline)
        self.used = 0

    def charge(self, amount: int = 1) -> None:
        self.used += amount
        if self.used > self.max_operations:
            raise ControllerError("Module operation budget exhausted")
        if time.monotonic() > self.deadline:
            raise ControllerError("Module wall-clock deadline exhausted")


def _source_selection_count(metadata: dict, name: str) -> int:
    value = metadata.get(name, 0)
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 0 <= value <= 1_000_000
    ):
        raise ControllerError(f"Invalid native source-selection {name}")
    return value


class ModuleRuntime:
    def __init__(
        self,
        engine: Any,
        acknowledgement: dict,
        situation: dict | None = None,
        *,
        personal_context: dict | None = None,
    ):
        self.engine = engine
        self.ack = copy.deepcopy(acknowledgement)
        self.cfg = self.ack["effective_configuration"]
        self.situation = copy.deepcopy(situation or {})
        self.personal_context = personal_context or {}
        from anisguard.controller.context_controller_meaning import resolve_meaning

        self.meaning_resolver = resolve_meaning
        self.meaning = None
        if set(self.situation) - {"history", "state", "utility"}:
            raise ControllerError("Unknown controller situation field")
        from context_controller_contract import reject_labels

        reject_labels(self.situation)
        self.deadline = time.perf_counter() + self.cfg["deadline_ms"] / 1000
        self.outputs: dict[str, Any] = {}
        self.counters = {
            name: {"calls": 0, "operations": 0, "ms": 0.0}
            for name in self.cfg["modules"]
        }
        self.budgets: dict[str, WorkBudget] = {}
        self.extra_requirements: set[str] = set()
        self.graph = None
        self.joint_state = None
        self.pending_joint_requirements: set[str] = set()
        self.features: dict = {}
        self.model_version = "no-prepared-methods"
        self.policy_version = "explicit-rules-v1"

    def set_deadline(self, absolute: float) -> None:
        self.deadline = min(self.deadline, absolute)

    def remaining(self) -> float:
        remaining = self.deadline - time.perf_counter()
        if remaining <= 0:
            raise ControllerError("Shared controller request deadline exhausted")
        return remaining

    def options(self, name: str) -> dict:
        return self.cfg["modules"][name]

    def enabled(self, name: str) -> bool:
        return self.options(name)["mode"] != "disabled"

    def active(self, name: str) -> bool:
        return self.options(name)["mode"] == "active"

    def source_retrieval_plan(self, base_plan: dict, native=None) -> tuple[dict, dict]:
        """Freeze a source-only strategy choice before ranked native retrieval."""
        if not isinstance(base_plan, dict):
            raise ControllerError("Source retrieval plan must be an object")
        plan = copy.deepcopy(base_plan)
        if plan.get("schema_version") != 1 or plan.get("strategy") not in {
            "bm25",
            "dense_spatial",
        }:
            raise ControllerError("Invalid base source retrieval plan")
        options = self.options("source_selection")
        mode, implementation = options["mode"], options["implementation"]
        baseline = plan["strategy"]
        action = (
            implementation
            if (mode == "active" and implementation in {"bm25", "dense_spatial"})
            else baseline
        )
        status = (
            "manual_choice"
            if (mode == "active" and implementation in {"bm25", "dense_spatial"})
            else "disabled_baseline"
        )
        plan["strategy"] = action
        receipt = {
            "schema_version": 1,
            "status": status,
            **copy.deepcopy(self.personal_context.get("source_decision_context", {})),
            "chosen_action": action,
            "propensity": 1.0,
            "eligible_actions": [action]
            if status == "manual_choice"
            else ["bm25", "dense_spatial"],
            "configuration_id": self.ack.get("configuration_id", "unknown"),
            "configuration_sha256": digest(self.cfg),
            "model_version": "source-selection-fixed-v1",
            "source_version": getattr(native, "index_revision", "unknown"),
            "learning_version": self.personal_context.get("learning_version"),
            "mode": mode,
            "implementation": implementation,
            "feedback_enabled": False,
            "shadow_strategy": None,
            "automatic_feedback": False,
        }
        return plan, receipt

    def observe_community_delivery(self, coverage: dict) -> None:
        if self.enabled("source_selection") and coverage["status"] != "not_requested":
            output = self.outputs.setdefault("source_selection", {})
            output["community_coverage"] = coverage

    def observe_source_selection(self, metadata: dict, elapsed_ms: float) -> dict:
        if not isinstance(metadata, dict) or metadata.get("strategy") not in {
            "bm25",
            "dense_spatial",
        }:
            raise ControllerError("Invalid native source-selection receipt")
        if (
            isinstance(elapsed_ms, bool)
            or not isinstance(elapsed_ms, (int, float))
            or not 0 <= elapsed_ms <= 30000
        ):
            raise ControllerError("Invalid native source-selection timing")
        if not self.enabled("source_selection"):
            return {"observed": False, "reason": "source_selection_disabled"}
        output = copy.deepcopy(
            self.outputs.get(
                "source_selection",
                {
                    "native_source_queries": 0,
                    "native_pool_candidates": 0,
                    "cache_hits": 0,
                    "computed_now_queries": 0,
                },
            )
        )
        cached = bool(metadata.get("cache_hit", False))
        output["native_source_queries"] += 1
        output["native_pool_candidates"] += _source_selection_count(
            metadata, "pool_count"
        )
        output["cache_hits"] += int(cached)
        output["computed_now_queries"] += int(not cached)
        self.counters["source_selection"]["calls"] += 1
        self.counters["source_selection"]["ms"] += float(elapsed_ms)
        self.outputs["source_selection"] = output
        return copy.deepcopy(output)

    def _record(
        self, name: str, began: float, output: dict, operations: int = 1
    ) -> dict:
        self.remaining()
        row = self.counters[name]
        row["calls"] += 1
        if name in self.budgets:
            row["operations"] = self.budgets[name].used
        else:
            row["operations"] += output.get("operations", operations)
        row["ms"] += (time.perf_counter() - began) * 1000
        self.outputs[name] = copy.deepcopy(output)
        return output

    def _budget(self, name: str) -> WorkBudget:
        if name not in self.budgets:
            self.budgets[name] = WorkBudget(
                self.options(name)["budget"].get("max_operations", 2_000_000),
                time.monotonic() + self.remaining(),
            )
        budget = self.budgets[name]
        budget.deadline = min(budget.deadline, time.monotonic() + self.remaining())
        return budget

    def _charge(self, name: str) -> WorkBudget:
        budget = self._budget(name)
        budget.charge()
        self.counters[name]["operations"] = budget.used
        return budget

    def prepare_context(
        self, request: dict, features: dict, interpretations: list
    ) -> None:
        self.features = copy.deepcopy(features)
        self.extra_requirements.clear()
        self.meaning = self.meaning_resolver(
            request,
            preferences=self.personal_context.get("preferences", []),
            learned=None,
        )

    def plan(self, request: dict, features: dict, baseline: list[str]) -> list[str]:
        self.features = copy.deepcopy(features)
        selected = list(baseline)
        if self.enabled("policy"):
            began = time.perf_counter()
            self._charge("policy")
            predicted = predict_requirements(features, self.engine.policy, "rules")
            self._record(
                "policy",
                began,
                {"requirements": predicted, "implementation": "rules"},
            )
            if self.active("policy"):
                selected = list(predicted)
        explicit = {
            requirement
            for feature, requirement in (
                ("asks_source", "current_source"),
                ("asks_tests", "tests"),
                ("asks_prior", "prior_intent"),
                ("asks_settings", "saved_settings"),
                ("asks_live", "runtime_adoption"),
                ("unresolved_reference", "prior_intent"),
                ("asks_action", "current_source"),
                ("debugging", "current_source"),
            )
            if features.get(feature) is True
        }
        selected = list(
            dict.fromkeys(selected + sorted(explicit) + sorted(self.extra_requirements))
        )
        if set(selected) - set(REQUIREMENTS):
            raise ControllerError("Unsupported evidence requirement")
        return selected

    def select(
        self,
        request: dict,
        features: dict,
        interpretations: list,
        plans: list,
        candidates: list,
        selected: list[str],
        groups: list,
        native: Any,
    ) -> list[str]:
        return selected

    def focus_lines(self, request: dict, candidates: list, selected: list) -> dict:
        from anisguard.controller.context_controller import (
            _active_observations,
            _relative,
            _roles,
        )

        root = Path(request["repo_scope"])
        anchors: dict[str, list[int]] = {}
        for observation in _active_observations(request):
            for path, spec in zip(
                observation_refs(observation, root),
                observation.get("evidence_refs", []),
            ):
                if isinstance(spec, dict) and "line_start" in spec:
                    anchors.setdefault(path, []).append(spec["line_start"])
        result = {}
        for candidate in candidates:
            if candidate["id"] not in selected:
                continue
            lines = anchors.get(_relative(candidate, root), [])
            focus = next(
                (
                    n
                    for n in lines
                    if candidate["line_start"] <= n <= candidate["line_end"]
                ),
                None,
            )
            if focus is None and "tests" in _roles(candidate, request):
                for offset, line in enumerate(candidate["content"].splitlines()):
                    if re.search(r"\bassert\b|EXPECT_|ASSERT_", line):
                        focus = candidate["line_start"] + offset
                        break
            if focus is not None:
                result[candidate["id"]] = focus
        return result

    def finish(self, result: dict) -> None:
        result["effective_configuration_ack"] = self.ack
        result["meaning"] = self.meaning
        result["graph"] = self.graph
        result["personal_learning_version"] = self.personal_context.get(
            "learning_version"
        )
        self.ack["personal_learning_version"] = self.personal_context.get(
            "learning_version"
        )
        result["module_execution"] = {
            name: {
                **row,
                "mode": self.options(name)["mode"],
                "implementation": self.options(name)["implementation"],
            }
            for name, row in self.counters.items()
        }
        result["module_outputs"] = self.outputs
        result["prepared_methods_version"] = self.model_version
        result["prepared_methods_bytes"] = getattr(
            self.engine, "prepared_methods_bytes", 0
        )
        result["policy_version"] = self.policy_version
        result["effective_configuration_ack"].update(
            {
                "prepared_methods_version": self.model_version,
                "policy_version": self.policy_version,
                "native_index_revision": self.engine.native.index_revision,
            }
        )
        result["graph_id"] = None
        result["learning_performed"] = False
        result["native_counters"] = copy.deepcopy(
            self.engine.native.last_response.get("counters", {})
        )
        for name, row in self.counters.items():
            if not self.enabled(name) and (
                row["calls"] or row["operations"] or name in self.outputs
            ):
                raise ControllerError(
                    f"Disabled module recorded work or output: {name}"
                )
