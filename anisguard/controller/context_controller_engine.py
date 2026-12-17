"""Explicitly selected persistent personal-controller service."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import socket
import sys
import threading
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any, Literal

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path

    _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))

from anisguard.controller.context_controller import (  # noqa: E402
    prepare_conversation_evidence,
    run_controller,
)
from anisguard.controller.context_controller_config import (
    ConfigurationScopes,  # noqa: E402
)
from anisguard.controller.context_controller_native import NativeEvidence  # noqa: E402
from anisguard.controller.context_controller_runtime import ModuleRuntime  # noqa: E402
from context_controller_contract import (  # noqa: E402
    ControllerError,
    digest,
    scoped_path,
    validate_request,
)

MAX_MESSAGE = 2 * 1024 * 1024


class ControllerEngine:
    """Own one native process/index and derived state for one exact repository."""

    enable_learning: bool = True
    capture_learning: bool = True
    _profile_learnings: dict[str, Any] = {}

    def __init__(
        self,
        repo: str | Path,
        binary: str | Path,
        *,
        methods: dict | None = None,
        policy: dict | None = None,
        presets: str | Path | None = None,
        enable_learning: bool = False,
        capture_learning: bool = True,
        defer_native_readiness: bool = False,
        use_source_snapshot: bool | Literal["compact"] = False,
    ):
        self.repo = Path(repo)
        self.scopes = ConfigurationScopes(self.repo, presets)
        self.enable_learning = enable_learning
        self.capture_learning = capture_learning
        self.use_source_snapshot = use_source_snapshot
        self.learning = None
        self.uncertainty_prior = None
        self._profile_learnings: dict[str, Any] = {}
        if enable_learning:
            from anisguard.controller.context_controller_learning import (
                ControllerLearning,
            )

            self.learning = ControllerLearning(self.repo)
        self.binary = Path(binary).resolve(strict=True)
        self.policy = copy.deepcopy(policy)
        self.methods = None
        if policy is not None and not isinstance(policy, dict):
            raise ControllerError("Prepared policy must be an object")
        if policy and policy.get("repo_scope") not in {None, str(self.repo)}:
            raise ControllerError("Foreign prepared policy")
        self.prepared_methods_bytes = 0
        digest(self.policy)
        self.native = NativeEvidence(
            self.binary,
            self.repo,
            timeout=60,
            **({"defer_readiness": True} if defer_native_readiness else {}),
            **(
                {"use_source_snapshot": self.use_source_snapshot}
                if self.use_source_snapshot
                else {}
            ),
        )
        self.startup_ms = self.native.startup_ms
        self.graph = None
        self.plan_cache = None
        self.outcomes: list[dict] = []
        self.reviewed_outcomes: list[dict] = []
        self.model_versions: dict[str, tuple] = {}
        self.model_previews: dict[str, dict] = {}
        self.model_receipts: dict[str, dict] = {}
        self.lock = threading.RLock()
        self.model_generation = 0
        self.request_count = 0
        self.preparation_ms = 0.0
        self._remember_models()

    def learning_for(self, profile_id: str | None = None) -> Any:
        if not getattr(self, "enable_learning", True):
            return None
        if not profile_id:
            return self.learning
        from anisguard.core import developer_profile

        try:
            valid_pid = developer_profile.resolve_profile_id(self.repo, profile_id)
        except developer_profile.DeveloperProfileError as err:
            raise ControllerError(str(err)) from err

        with self.lock:
            if getattr(self, "_profile_learnings", None) is None:
                self._profile_learnings = {}
            if valid_pid not in self._profile_learnings:
                from anisguard.controller.context_controller_learning import (
                    ControllerLearning,
                )

                self._profile_learnings[valid_pid] = ControllerLearning(
                    self.repo, profile_id=valid_pid
                )
            return self._profile_learnings[valid_pid]

    def _resolve_learning(self, message: dict) -> Any:
        if not getattr(self, "enable_learning", True):
            raise ControllerError(
                "Select the experimental Learning Lab route explicitly"
            )
        supplied_profile_id = message.get("developer_profile_id") or message.get(
            "profile_id"
        )
        handle = message.get("context_handle")
        client_id = message.get("client_id")

        profile_id = (
            self._learning_handle_profile(handle, client_id, supplied_profile_id)
            if handle
            else self._resolve_unbound_profile(supplied_profile_id)
        )

        learning = self.learning_for(profile_id)
        if learning is None:
            learning = self.learning
        if learning is None:
            raise ControllerError(
                "Select the experimental Learning Lab route explicitly"
            )
        return learning

    @staticmethod
    def _bound_profile(supplied, bound, mismatch_message):
        if supplied is None:
            return bound
        if bound is None:
            raise ControllerError(
                "Supplied developer profile is not permitted on an unprofiled handle"
            )
        if supplied != bound:
            raise ControllerError(mismatch_message)
        return bound

    def _learning_handle_profile(self, handle, client_id, supplied_profile_id):
        scopes = getattr(self, "scopes", None)
        if scopes is None or not hasattr(scopes, "freeze"):
            raise ControllerError("Unknown or expired conversation handle")
        if not client_id:
            raise ControllerError("Explicit client identifier required for handle")
        acknowledgement = scopes.freeze(handle, client_id)
        return self._bound_profile(
            supplied_profile_id,
            acknowledgement.get("developer_profile_id"),
            "Mismatched developer profile identity for bound handle",
        )

    def _resolve_unbound_profile(self, supplied_profile_id):
        if supplied_profile_id is None:
            return None

        from anisguard.core import developer_profile

        try:
            return developer_profile.resolve_profile_id(self.repo, supplied_profile_id)
        except developer_profile.DeveloperProfileError as err:
            raise ControllerError(str(err)) from err

    def prepare_selection(self, configuration: dict) -> dict:
        """No-op under the unified v3.0 native engine (disabled switchboard retired)."""
        return {"prepared": False, "reason": "unified_native_engine"}

    def model_id(self) -> str:
        return digest({"policy": self.policy, "methods": None})

    def _remember_models(self) -> str:
        identity = self.model_id()
        self.model_versions[identity] = (self.policy, None)
        return identity

    def _invalidate_derived(self) -> None:
        self.graph = None
        self.plan_cache = None
        self.model_generation += 1
        self.prepared_methods_bytes = 0

    @staticmethod
    def _lab_source_feedback_preview(learning, message: dict) -> dict:
        if not isinstance(message.get("source_feedback"), dict):
            raise ControllerError("Source feedback preview payload is required")
        handle = message.get("context_handle")
        client_id = message.get("client_id")
        if (
            not isinstance(handle, str)
            or not handle
            or not isinstance(client_id, str)
            or not client_id
        ):
            raise ControllerError("Active handle and client are required")
        return learning.preview_source_feedback(
            {
                **message["source_feedback"],
                "context_handle": handle,
                "client_id": client_id,
            }
        )

    def _lab_compare(self, learning, message: dict) -> dict:
        profiles = message.get(
            "profiles",
            ["baseline", "personal_discrete", "personal_hamiltonian"],
        )
        if not isinstance(profiles, list) or not 1 <= len(profiles) <= 8:
            raise ControllerError("Compare one to eight named configurations")
        original = learning.episode(message["run_id"])
        if original["client_id"] != message["client_id"]:
            raise ControllerError(
                "Comparison client differs from captured conversation"
            )
        comparisons = []
        for profile in profiles:
            handle = None
            try:
                opened = self.dispatch(
                    {
                        "op": "open",
                        "client_id": message["client_id"],
                        "profile": profile,
                        **(
                            {"developer_profile_id": original["developer_profile_id"]}
                            if original.get("developer_profile_id")
                            else {}
                        ),
                    }
                )
                handle = opened["context_handle"]
                result = self.run(
                    handle,
                    message["client_id"],
                    original["request"],
                    learning_identity=(
                        original["context_handle"],
                        original["client_id"],
                    ),
                )
                comparisons.append({"profile": profile, "result": result})
            except (ControllerError, RuntimeError) as error:
                comparisons.append({"profile": profile, "error": str(error)})
            finally:
                if handle:
                    self.scopes.close(handle, message["client_id"])
        return {
            "comparisons": comparisons,
            "original_model_version": original["model_version"],
            "configuration_promotion_performed": False,
        }

    def _lab_dispatch(self, operation: str, message: dict) -> dict:
        learning = self._resolve_learning(message)
        with self.lock:
            if operation in {"lab_run", "lab_replay", "lab_transfer"}:
                return self._run_lab_evaluation(learning, operation, message)
            if operation == "lab_compare":
                return self._lab_compare(learning, message)
            if operation in {"lab_feedback_apply", "lab_forget", "lab_reverse"}:
                return self._apply_lab_review(learning, operation, message)
            return self._preview_or_inspect_lab(learning, operation, message)

    def _preview_or_inspect_lab(self, learning, operation: str, message: dict) -> dict:
        if operation == "lab_status":
            return learning.status()
        if operation == "lab_get_run":
            return {"episode": learning.episode(message["run_id"])}
        if operation == "lab_feedback_preview":
            if "source_feedback" in message:
                return self._lab_source_feedback_preview(learning, message)
            return learning.preview(message)
        if operation == "lab_improvement_preview":
            acknowledgement = self.scopes.freeze(
                message["context_handle"], message["client_id"]
            )
            return learning.improvement_preview(
                message,
                configuration=acknowledgement["effective_configuration"],
                runtime_engine=self,
            )
        if operation == "lab_feedback_reject":
            return learning.reject(message)
        if operation == "lab_review_history":
            return learning.history(message.get("limit", 16))
        if operation == "lab_forget_preview":
            return learning.preview(message, forget=True)
        raise ControllerError("Unknown Learning Lab operation")

    def _apply_lab_review(self, learning, operation: str, message: dict) -> dict:
        source_feedback_context = (
            (message["context_handle"], message["client_id"])
            if isinstance(message.get("context_handle"), str)
            and isinstance(message.get("client_id"), str)
            else None
        )
        if operation == "lab_reverse":
            receipt = learning.reverse(
                message, source_feedback_context=source_feedback_context
            )
        else:
            configuration = (
                self.scopes.freeze(message["context_handle"], message["client_id"])[
                    "effective_configuration"
                ]
                if message.get("context_handle")
                else None
            )
            receipt = learning.apply(
                message,
                forget=operation == "lab_forget",
                configuration=configuration,
                runtime_engine=self,
                source_feedback_context=source_feedback_context,
            )
        self._invalidate_derived()
        return receipt

    def _run_lab_evaluation(self, learning, operation: str, message: dict) -> dict:
        learning_identity = None
        if operation == "lab_replay":
            original = learning.episode(message["run_id"])
            if original["client_id"] != message["client_id"]:
                raise ControllerError(
                    "Replay client differs from captured conversation"
                )
            request = original["request"]
            learning_identity = (original["context_handle"], original["client_id"])
        else:
            request = message["request"]
        if operation == "lab_transfer" and message.get("source_run_id"):
            original = learning.episode(message["source_run_id"])

            def identityless(value):
                return {k: v for k, v in value.items() if k != "request_id"}

            if digest(identityless(request)) == digest(
                identityless(original["request"])
            ):
                raise ControllerError(
                    "A corrected-example replay is not a new situation"
                )
        result = self.run(
            message["context_handle"],
            message["client_id"],
            request,
            turn_override=message.get("turn_override"),
            situation=message.get("situation"),
            learning_identity=learning_identity,
        )
        result["learning_evaluation"] = {
            "kind": "corrected_example_replay"
            if operation == "lab_replay"
            else "new_situation_after_update"
            if operation == "lab_transfer"
            else "observed_before_feedback",
            "transfer_quality": "unqualified_without_independent_review",
            "evaluation_targets_used_as_inputs": False,
        }
        return result

    def _complete_source_selection(self, result: dict, learning: Any) -> None:
        selection = result.get("source_selection")
        if isinstance(selection, dict):
            decision_receipt = selection.get("decision")
            if isinstance(decision_receipt, dict):
                decision_receipt["execution_recorded"] = False
                if not self.capture_learning:
                    decision_receipt["execution_reason"] = "process_capture_disabled"
                elif (
                    learning is not None
                    and decision_receipt.get("recorded") is True
                    and selection.get("status") == "executed"
                    and isinstance(selection.get("queries"), list)
                    and selection["queries"]
                ):
                    query_rows = selection["queries"]
                    valid_query_receipts = all(
                        isinstance(row, dict)
                        and row.get("strategy") in {"bm25", "dense_spatial"}
                        and all(
                            type(row.get(name, 0)) is int
                            and 0 <= row.get(name, 0) <= 1_000_000
                            for name in (
                                "pool_count",
                                "dense_vectors_computed",
                                "dense_clusters_formed",
                                "shadow_dense_vectors_computed",
                                "shadow_dense_clusters_formed",
                            )
                        )
                        and type(row.get("cache_hit", False)) is bool
                        and type(
                            row.get("computed_now", not row.get("cache_hit", False))
                        )
                        is bool
                        and not (
                            row.get("cache_hit", False)
                            and row.get("computed_now", False)
                        )
                        and (
                            row.get("cache_hit", False) or row.get("computed_now", True)
                        )
                        for row in query_rows
                    )
                    strategies = {
                        row.get("strategy")
                        for row in query_rows
                        if isinstance(row, dict)
                    }
                    decision_id = decision_receipt.get("decision_id")
                    decision_sha256 = decision_receipt.get("decision_sha256")
                    if (
                        valid_query_receipts
                        and len(strategies) == 1
                        and selection.get("strategy") in strategies
                        and isinstance(decision_id, str)
                        and isinstance(decision_sha256, str)
                    ):
                        cache_hit = all(
                            row.get("cache_hit", False) for row in query_rows
                        )
                        computed_now = any(
                            row.get("computed_now", not row.get("cache_hit", False))
                            for row in query_rows
                        )
                        dense_work = sum(
                            row.get("dense_vectors_computed", 0)
                            for row in query_rows
                            if row.get("computed_now", not row.get("cache_hit", False))
                            and type(row.get("dense_vectors_computed", 0)) is int
                        )
                        execution = learning.complete_source_decision(
                            decision_id,
                            decision_sha256,
                            {
                                "status": "success",
                                "source_packet_sha256": hashlib.sha256(
                                    result["packet"].encode("utf-8")
                                ).hexdigest(),
                                "native_index_revision": str(
                                    self.native.index_revision
                                ),
                                "actual_strategy": selection["strategy"],
                                "candidate_count": sum(
                                    row.get("pool_count", 0)
                                    for row in query_rows
                                    if type(row.get("pool_count", 0)) is int
                                ),
                                "selected_count": len(result.get("selected_ids", [])),
                                "delivered_count": len(
                                    result.get("assessment", {}).get(
                                        "delivered_ids", []
                                    )
                                ),
                                "cache_hit": cache_hit,
                                "computed_now": computed_now,
                                "dense_vectors_computed": dense_work,
                            },
                        )
                        decision_receipt.update(execution)
                    else:
                        decision_receipt["execution_reason"] = (
                            "native_strategy_or_decision_unverified"
                        )
                else:
                    decision_receipt["execution_reason"] = (
                        "native_source_execution_unverified"
                    )
                result.get("assessment", {}).get("source_selection", {}).update(
                    decision=copy.deepcopy(decision_receipt)
                )

    def _prepare_continuity(
        self, continuity: dict | None, source_maximum_bytes: int
    ) -> tuple[dict | None, str, dict]:
        # Resolve saved project continuity once before queueing. Explicit turn
        # controls take precedence; the source allowance remains independent.
        continuity_source = "not_requested"
        if continuity is not None:
            from anisguard.controller.context_controller import (
                validate_continuity_options,
            )

            supplied_cap = "maximum_packet_bytes" in continuity
            continuity = validate_continuity_options(continuity)
            continuity_source = "turn" if supplied_cap else "default"
            if not supplied_cap and continuity["mode"] == "automatic":
                path = self.scopes.storage.path(".agents/shield_config.json")
                try:
                    saved = {}
                    if path.exists():
                        raw_settings = self.scopes.storage.read_bytes(
                            ".agents/shield_config.json", 262144
                        )
                        if len(raw_settings) > 262144:
                            raise ControllerError(
                                "Repository continuity settings are oversized"
                            )
                        saved = json.loads(raw_settings.decode("utf-8"))
                        if not isinstance(saved, dict):
                            raise ValueError("settings must be an object")
                    from anisguard.core import workflow_profiles

                    preference = workflow_profiles.applied_evidence_preference(saved)
                    continuity["maximum_packet_bytes"] = preference[
                        "continuity_packet_max_bytes"
                    ]
                    continuity_source = (
                        "repository_saved"
                        if preference["continuity_explicit"]
                        else "repository_legacy"
                    )
                except (OSError, ValueError) as error:
                    raise ControllerError(
                        "Invalid repository continuity settings"
                    ) from error
        from context_controller_contract import delivery_budget

        limits = delivery_budget(
            source_maximum_bytes,
            continuity["maximum_packet_bytes"]
            if continuity is not None and continuity["mode"] == "automatic"
            else 0,
        )
        return continuity, continuity_source, limits

    def _wait_for_native_startup(
        self, request_deadline: float, mark_phase: Callable[[str], None]
    ) -> float:
        if not getattr(self.native, "startup_pending", False):
            return 0.0
        if request_deadline - time.perf_counter() < 0.01:
            raise ControllerError("Request deadline expired before retrieval")
        mark_phase("native_startup_wait")
        started = time.perf_counter()
        self.native.wait_ready()
        waited = time.perf_counter() - started
        self.startup_ms = self.native.startup_ms
        return waited

    def _run_conversation_evidence(
        self,
        submitted: dict,
        continuity: dict | None,
        continuity_source: str,
        max_bytes: int,
    ) -> tuple[str, dict | None]:
        if continuity is None:
            return "", None
        section, receipt = prepare_conversation_evidence(
            self.repo, submitted, continuity, max_bytes
        )
        if receipt is not None:
            receipt["control_source"] = continuity_source
        return section, receipt

    def _personal_context(
        self,
        learning,
        submitted: dict,
        acknowledgement: dict,
        identity: tuple[str, str],
    ) -> dict:
        learning_handle, learning_client = identity
        decision_context = {
            "request_id": submitted["request_id"],
            "context_handle": learning_handle,
            "client_id": learning_client,
        }
        if submitted.get("task_id"):
            decision_context["task_id"] = submitted["task_id"]
        if not learning:
            return {
                "source_decision_context": decision_context,
                "source_decision_persistence_enabled": False,
                "source_outcomes": [],
            }
        modules = acknowledgement["effective_configuration"]["modules"]
        with learning.lock:
            learning.synchronize()
            context = {
                "preferences": learning.applicable_preferences(
                    submitted, learning_handle, learning_client, synchronize=False
                ),
                "models": learning.models_for(
                    submitted,
                    learning_handle,
                    learning_client,
                    components={
                        key
                        for key, module in (
                            ("grounding", "grounding"),
                            ("circuit", "uncertainty"),
                        )
                        if modules[module]["mode"] != "disabled"
                    },
                    synchronize=False,
                ),
                "learning_version": learning.state["version"],
                "source_decision_context": decision_context,
                # Capture governs persistence of the minimal decision receipt.
                "source_decision_persistence_enabled": bool(self.capture_learning),
            }
            source_options = modules["source_selection"]
            if (
                source_options["mode"] == "active"
                and source_options["implementation"] == "adaptive"
                and modules["feedback"]["mode"] == "active"
            ):
                context["source_outcomes"] = learning.source_outcomes_for(
                    learning_handle,
                    learning_client,
                    request_id=submitted["request_id"],
                    task_id=submitted.get("task_id"),
                )
        return context

    def _capture_run(
        self,
        result: dict,
        learning,
        identity: tuple[str, str],
        runtime,
        mark_phase,
        queued: float,
        retrieval_started: float,
    ) -> bool:
        if learning and self.capture_learning:
            mark_phase("learning_capture")
            learning_handle, learning_client = identity
            capture_allowance = runtime.remaining()
            capture_began = time.perf_counter()
            result["learning_capture"] = learning.capture(
                result,
                learning_handle,
                learning_client,
                deadline_s=capture_allowance,
            )
            result["episode_id"] = result["learning_capture"].get("episode_id")
            result["learning_capture_ms"] = (time.perf_counter() - capture_began) * 1000
            result["retrieval_end_to_end_ms"] = (
                time.perf_counter() - retrieval_started
            ) * 1000
            result["controller_run_total_ms"] = (time.perf_counter() - queued) * 1000
            result["retrieval_target_met"] = result["retrieval_end_to_end_ms"] <= 2500
            return True
        if not self.capture_learning:
            result["learning_capture"] = {
                "captured": False,
                "reason": "process_capture_disabled",
                "status": "disabled",
            }
        return False

    def _retrieve(
        self, runtime, *, submitted, config, limits, conversation_evidence
    ) -> dict:
        remaining_ms = runtime.remaining() * 1000
        if remaining_ms < 10:
            raise ControllerError("Request deadline expired before retrieval")
        return run_controller(
            submitted,
            {
                "mode": "isolated",
                "policy": "rules",
                "contrast": False,
                "order": config["order"],
                "max_bytes": config["max_bytes"],
                "max_candidates": config["max_candidates"],
                "max_revisions": config["max_revisions"],
                "task_guidance": config["task_guidance"],
                **(
                    {"packet_profile": config["packet_profile"]}
                    if "packet_profile" in config
                    else {}
                ),
                "timeout_s": remaining_ms / 1000,
            },
            self.native,
            runtime=runtime,
            delivery_limits=limits,
            **(
                {"conversation_evidence": conversation_evidence}
                if conversation_evidence[1] is not None
                else {}
            ),
        )

    def _retrieve_with_source_refresh(self, runtime, retrieve, restart_runtime):
        from anisguard.controller.context_controller_native import (
            NativeSourceDriftError,
        )

        timings = {"source_drift_detection_ms": 0.0, "source_refresh_ms": 0.0}
        retrieval_started = time.perf_counter()
        try:
            result = retrieve(runtime)
        except NativeSourceDriftError as drift_error:
            timings["source_drift_detection_ms"] = (
                time.perf_counter() - retrieval_started
            ) * 1000
            refresh_began = time.perf_counter()
            try:
                self._refresh_native()
            except TimeoutError as error:
                failure = ControllerError(
                    "Source-index refresh exceeded its bounded lifecycle allowance"
                )
                failure.source_drift_paths = drift_error.paths
                raise failure from error
            except Exception as error:
                error.source_drift_paths = drift_error.paths
                raise
            timings["source_refresh_ms"] = (time.perf_counter() - refresh_began) * 1000
        else:
            return result, runtime, retrieval_started, timings

        # Source rebuilding has its own allowance. Fresh retrieval and capture
        # share a new request deadline after the replacement index is ready.
        retrieval_started = time.perf_counter()
        runtime = restart_runtime(retrieval_started)
        try:
            result = retrieve(runtime)
        except NativeSourceDriftError as drift_error:
            failure = ControllerError(
                "Source index changed again after bounded refresh; refusing stale delivery"
            )
            failure.source_drift_paths = drift_error.paths
            raise failure from drift_error
        timings["source_index_refreshed_after_drift"] = True
        return result, runtime, retrieval_started, timings

    def run(
        self,
        handle: str,
        client_id: str,
        request: dict,
        *,
        turn_override: dict | None = None,
        situation: dict | None = None,
        learning_identity: tuple[str, str] | None = None,
        continuity: dict | None = None,
    ) -> dict:
        queued = time.perf_counter()
        submitted = dict(validate_request(request))
        if submitted["repo_scope"] != str(self.repo):
            raise ControllerError("Request and engine repository scopes differ")
        # Freeze before waiting for native execution. A subsequent configure
        # affects the next request, never this already-acknowledged snapshot.
        acknowledgement = self.scopes.freeze(handle, client_id, turn_override)
        config = acknowledgement["effective_configuration"]
        continuity, continuity_source, limits = self._prepare_continuity(
            continuity, config["max_bytes"]
        )
        acknowledgement["delivery_budget"] = limits
        acknowledgement["delivery_budget_id"] = digest(limits)
        acknowledgement["continuity_control_source"] = continuity_source
        profile_id = acknowledgement.get("developer_profile_id")
        request_deadline = queued + config["deadline_ms"] / 1000
        phases: list[dict[str, Any]] = []
        current_phase = "queue_wait"
        phase_start = queued

        def mark_phase(next_phase: str) -> None:
            nonlocal current_phase, phase_start
            now = time.perf_counter()
            phases.append({"phase": current_phase, "ms": (now - phase_start) * 1000})
            current_phase = next_phase
            phase_start = now

        allowance = config["deadline_ms"] / 1000 - (time.perf_counter() - queued)
        if allowance <= 0 or not self.lock.acquire(timeout=allowance):
            error = ControllerError("Request deadline expired while queued")
            now = time.perf_counter()
            phases.append({"phase": "queue_wait", "ms": (now - queued) * 1000})
            error.engine_failure_phase = "queue_wait"
            error.engine_stage_timings_ms = phases
            error.engine_total_ms = (now - queued) * 1000
            error.engine_remaining_ms = 0.0
            raise error
        try:
            locked_at = time.perf_counter()
            mark_phase("profile_sync")
            remaining_ms = config["deadline_ms"] - (time.perf_counter() - queued) * 1000
            if remaining_ms < 10:
                raise ControllerError("Request deadline expired while queued")
            learning_handle, learning_client = learning_identity or (handle, client_id)
            personal_context_started = time.perf_counter()
            learning = self.learning_for(profile_id)
            personal_context = self._personal_context(
                learning, submitted, acknowledgement, (learning_handle, learning_client)
            )
            personal_context_ms = (
                time.perf_counter() - personal_context_started
            ) * 1000
            mark_phase("conversation_preparation")
            conversation_evidence = self._run_conversation_evidence(
                submitted, continuity, continuity_source, config["max_bytes"]
            )
            startup_wait_s = self._wait_for_native_startup(request_deadline, mark_phase)
            # Initially the native build completed before the request began.
            # Credit only the wait left after conversation sampling.
            request_deadline += startup_wait_s
            mark_phase("native_retrieval")

            def make_runtime(deadline):
                value = ModuleRuntime(
                    self, acknowledgement, situation, personal_context=personal_context
                )
                value.ack["learning_context_identity"] = {
                    "context_handle": learning_handle,
                    "client_id": learning_client,
                    "source": "explicit_replay_or_comparison"
                    if learning_identity
                    else "current_conversation",
                }
                value.set_deadline(deadline)
                return value

            def restart_runtime(started):
                nonlocal request_deadline
                request_deadline = started + config["deadline_ms"] / 1000
                return make_runtime(request_deadline)

            retrieve = partial(
                self._retrieve,
                submitted=submitted,
                config=config,
                limits=limits,
                conversation_evidence=conversation_evidence,
            )
            result, runtime, retrieval_started, source_metrics = (
                self._retrieve_with_source_refresh(
                    make_runtime(request_deadline), retrieve, restart_runtime
                )
            )
            self._complete_source_selection(result, learning)
            next_request_count = self.request_count + 1
            result.update(
                {
                    "engine_schema_version": 2,
                    "engine_request_count": next_request_count,
                    "native_process_id": self.native._process.pid,
                    "model_generation": self.model_generation,
                    "startup_ms": self.startup_ms,
                    "learning_preparation_ms": self.preparation_ms,
                    "personal_context_ms": personal_context_ms,
                    "queue_ms": (locked_at - queued) * 1000,
                    "native_startup_wait_ms": startup_wait_s * 1000,
                    "retrieval_end_to_end_ms": (time.perf_counter() - retrieval_started)
                    * 1000,
                    "retrieval_target_ms": 2500,
                    **source_metrics,
                    "controller_run_total_ms": (time.perf_counter() - queued) * 1000,
                    "state_persistence": (
                        "native index and derived state persist for this engine process"
                    ),
                }
            )
            result["retrieval_target_met"] = result["retrieval_end_to_end_ms"] <= 2500
            if profile_id:
                result["developer_profile_id"] = profile_id
            result["personal_context"] = personal_context
            capture_enabled = self._capture_run(
                result,
                learning,
                (learning_handle, learning_client),
                runtime,
                mark_phase,
                queued,
                retrieval_started,
            )
            deadline_elapsed_ms = (
                result["retrieval_end_to_end_ms"]
                if source_metrics.get("source_index_refreshed_after_drift")
                else result["controller_run_total_ms"] - startup_wait_s * 1000
            )
            if not capture_enabled and deadline_elapsed_ms > config["deadline_ms"]:
                raise ControllerError(
                    "Request deadline exhausted including retrieval and capture"
                )
            mark_phase("completed")
            self.request_count = next_request_count
            return result
        except Exception as error:
            now = time.perf_counter()
            phases.append({"phase": current_phase, "ms": (now - phase_start) * 1000})
            error.engine_failure_phase = current_phase
            error.engine_stage_timings_ms = phases
            error.engine_total_ms = (now - queued) * 1000
            error.engine_remaining_ms = max(0.0, (request_deadline - now) * 1000)
            raise
        finally:
            self.lock.release()

    def preview_models(self, *args: Any, **kwargs: Any) -> dict:
        raise ControllerError(
            "Legacy switchboard model fitting retired; use unified_learning.py"
        )

    def apply_models(self, *args: Any, **kwargs: Any) -> dict:
        raise ControllerError(
            "Legacy switchboard model fitting retired; use unified_learning.py"
        )

    def rollback_models(self, *args: Any, **kwargs: Any) -> dict:
        raise ControllerError(
            "Legacy switchboard model fitting retired; use unified_learning.py"
        )

    def dispatch(self, message: dict) -> dict:
        if not isinstance(message, dict):
            raise ControllerError("Controller message must be an object")
        if message.get("repo_scope", str(self.repo)) != str(self.repo):
            raise ControllerError("Foreign controller scope")
        operation = message.get("op")
        if operation in ("open", "configure", "inspect", "close", "run"):
            return self._dispatch_conversation(operation, message)
        if isinstance(operation, str) and operation.startswith("lab_"):
            return self._lab_dispatch(operation, message)
        if operation in (
            "repository_preview",
            "repository_apply",
            "repository_rollback",
        ):
            return self._dispatch_repository(operation, message)
        if operation in (
            "models_preview",
            "models_apply",
            "models_rollback",
            "models_export",
        ):
            return self._dispatch_models(operation, message)
        if operation in ("feedback", "refresh"):
            return self._dispatch_maintenance(operation, message)
        if operation == "task_focus":
            return self._dispatch_task_focus(message)
        if operation == "developer_profile":
            return self._dispatch_developer_profile(message)
        raise ControllerError("Unknown controller operation")

    def _dispatch_conversation(self, operation: str, message: dict) -> dict:
        if operation == "open":
            opened = self.scopes.open(
                message["client_id"],
                profile=message.get("profile"),
                developer_profile_id=message.get("developer_profile_id"),
            )
            opened["preparation"] = self.prepare_selection(
                self.scopes.freeze(opened["context_handle"], message["client_id"])[
                    "effective_configuration"
                ]
            )
            return opened
        if operation == "configure":
            configured = self.scopes.configure(
                message["context_handle"], message["client_id"], message["patch"]
            )
            configured["preparation"] = self.prepare_selection(
                configured["effective_configuration"]
            )
            return configured
        if operation == "inspect":
            return self.scopes.freeze(message["context_handle"], message["client_id"])
        if operation == "close":
            return self.scopes.close(message["context_handle"], message["client_id"])

        return self.run(
            message["context_handle"],
            message["client_id"],
            message["request"],
            turn_override=message.get("turn_override"),
            situation=message.get("situation"),
            continuity=message.get("continuity"),
        )

    def _dispatch_repository(self, operation: str, message: dict) -> dict:
        if operation == "repository_preview":
            return self.scopes.preview_repository(message["patch"])
        if operation == "repository_apply":
            return self.scopes.apply_repository(
                message["preview"], message["acknowledgement"]
            )
        return self.scopes.rollback_repository(
            message["receipt_id"], message["acknowledgement"]
        )

    def _dispatch_models(self, operation: str, message: dict) -> dict:
        if operation == "models_preview":
            return self.preview_models(
                message["examples"],
                config=message.get("config"),
                histories=message.get("histories", ()),
                transitions=message.get("transitions", ()),
                utility_cases=message.get("utility_cases", ()),
                outcomes=message.get("outcomes", ()),
            )
        if operation == "models_apply":
            return self.apply_models(
                message["preview_id"],
                message["acknowledgement"],
                message["reviewer"],
                message["reviewer_kind"],
            )
        if operation == "models_rollback":
            return self.rollback_models(
                message["receipt_id"], message["acknowledgement"]
            )
        return {
            "schema_version": 2,
            "repo_scope": str(self.repo),
            "version": self.model_id(),
            "policy": copy.deepcopy(self.policy),
            "methods": self.methods.to_state() if self.methods else None,
            "receipts": copy.deepcopy(self.model_receipts),
            "persistence": "caller must save this explicitly",
        }

    def _dispatch_maintenance(self, operation: str, message: dict) -> dict:
        if operation == "feedback":
            raise ControllerError(
                "Legacy controller feedback retired; use unified_learning.py"
            )
        with self.lock:
            self._refresh_native(preserve_previous=False)
            return {
                "refreshed": True,
                "startup_ms": self.native.startup_ms,
                "index_revision": self.native.index_revision,
            }

    def _dispatch_task_focus(self, message: dict) -> dict:
        from anisguard.core import task_focus

        action = (
            message.get("action")
            or message.get("focus_op")
            or message.get("operation")
            or message.get("sub_op")
        )
        handle = message.get("context_handle") or message.get("conversation_id")
        if not handle or not isinstance(handle, str):
            raise ControllerError(
                "Active conversation handle required; restart recovery "
                "requires a live handle"
            )
        client_id = message.get("client_id")
        if not client_id or not isinstance(client_id, str):
            raise ControllerError("Client identity required for task focus operations")
        with self.scopes.lock:
            if handle not in self.scopes.handles:
                raise ControllerError(
                    f"Unknown or expired conversation handle: {handle}"
                )
            handle_row = self.scopes.handles[handle]
            if handle_row["client_id"] != client_id:
                raise ControllerError(
                    "Conversation handle belongs to a different client"
                )
            if handle_row.get("expires", 0) <= time.monotonic():
                raise ControllerError("Conversation handle has expired")

        ack = self.scopes.freeze(handle, client_id)
        derived_profile_id = ack.get("developer_profile_id")
        supplied_profile_id = message.get("developer_profile_id") or message.get(
            "profile_id"
        )
        profile_id = self._bound_profile(
            supplied_profile_id,
            derived_profile_id,
            "Supplied developer_profile_id does not match active handle acknowledgement",
        )
        identity = {
            "conversation_id": handle,
            "client_id": client_id,
            "profile_id": profile_id,
        }
        if action in ("preview_recovery", "acknowledge_recovery"):
            return self._review_focus_recovery(
                action,
                message,
                conversation_id=handle,
                client_id=client_id,
                profile_id=profile_id,
            )
        if action in {"recover", "recover_focus"}:
            return task_focus.recover_focus(
                self.repo,
                receipt_id=message.get("receipt_id"),
                expected_revision=message.get("expected_revision"),
                **identity,
            )
        return self._dispatch_focus_action(action, message, identity)

    def _review_focus_recovery(
        self, action, message: dict, *, conversation_id, client_id, profile_id
    ) -> dict:
        from anisguard.core import task_focus

        try:
            if action == "preview_recovery":
                return task_focus.preview_focus_recovery(
                    self.repo,
                    client_id=client_id,
                    profile_id=profile_id,
                    new_conversation_id=conversation_id,
                )
            preview_id = message.get("preview_id")
            acknowledgement = message.get("acknowledgement")
            receipt_id = message.get("receipt_id")
            expected_revision = message.get("expected_revision")
            if (
                not isinstance(preview_id, str)
                or not isinstance(acknowledgement, str)
                or not isinstance(receipt_id, str)
                or type(expected_revision) is not int
            ):
                raise ControllerError(
                    "Recovery acknowledgement requires preview, receipt, "
                    "revision and acknowledgement"
                )
            return task_focus.acknowledge_focus_recovery(
                self.repo,
                preview_id=preview_id,
                acknowledgement=acknowledgement,
                receipt_id=receipt_id,
                expected_revision=expected_revision,
                client_id=client_id,
                profile_id=profile_id,
                new_conversation_id=conversation_id,
            )
        except task_focus.TaskFocusError as error:
            raise ControllerError(str(error)) from error

    def _dispatch_focus_action(self, action, message: dict, identity: dict) -> dict:
        from anisguard.core import task_focus

        try:
            if action == "inspect":
                return {
                    "success": True,
                    "state": task_focus.inspect_focus(
                        self.repo,
                        **identity,
                    ),
                }
            if action == "request_interruption":
                return task_focus.request_interruption(
                    self.repo,
                    message["parent_task_id"],
                    message["child_focus"],
                    focus_kind=message.get("focus_kind", "interrupt"),
                    owner_source_locator=message.get("owner_source_locator"),
                    instruction_text=message.get("instruction_text"),
                    return_policy=message.get("return_policy"),
                    expected_revision=message.get("expected_revision"),
                    source_paths=tuple(message.get("source_paths", ())),
                    **identity,
                )
            if action == "reach_safe_boundary":
                return task_focus.reach_safe_boundary(
                    self.repo,
                    message["interruption_id"],
                    expected_revision=message.get("expected_revision"),
                    **identity,
                )
            if action == "reconcile_operations":
                return task_focus.reconcile_operations(
                    self.repo,
                    message["interruption_id"],
                    in_flight_receipts=message.get("in_flight_receipts"),
                    expected_revision=message.get("expected_revision"),
                    **identity,
                )
            if action == "evaluate_return":
                return task_focus.evaluate_return(
                    self.repo,
                    message["interruption_id"],
                    owner_instruction=message.get("owner_instruction"),
                    **identity,
                )
            if action == "resume_parent":
                return task_focus.resume_parent(
                    self.repo,
                    message["interruption_id"],
                    force=message.get("force", False),
                    owner_instruction=message.get("owner_instruction"),
                    expected_revision=message.get("expected_revision"),
                    **identity,
                )
            if action == "cancel_focus":
                return task_focus.cancel_focus(
                    self.repo,
                    message["interruption_id"],
                    owner_instruction=message.get("owner_instruction"),
                    expected_revision=message.get("expected_revision"),
                    **identity,
                )
            if action == "reverse_focus":
                return task_focus.reverse_focus(
                    self.repo,
                    message["receipt_id"],
                    expected_revision=message.get("expected_revision"),
                    **identity,
                )
            raise ControllerError(f"Unknown task_focus action: {action}")
        except task_focus.TaskFocusError as error:
            raise ControllerError(str(error)) from error

    def _dispatch_developer_profile(self, message: dict) -> dict:
        from anisguard.core import developer_profile

        action = (
            message.get("action")
            or message.get("profile_op")
            or message.get("operation")
            or message.get("sub_op")
        )
        profile_id = message.get("profile_id") or message.get("developer_profile_id")
        try:
            if action in ("list", "get"):
                return self._read_developer_profile(action, profile_id)
            if action == "create":
                return developer_profile.create_profile(
                    self.repo,
                    profile_id=profile_id,
                    display_name=message.get("display_name"),
                    style_preferences=message.get("style_preferences"),
                    enterprise_mode=message.get("enterprise_mode", False),
                )
            if action == "set_active":
                return developer_profile.set_active_profile(
                    self.repo,
                    profile_id=profile_id,
                )
            if action == "update":
                return developer_profile.update_profile(
                    self.repo,
                    profile_id=profile_id,
                    display_name=message.get("display_name"),
                    style_preferences=message.get("style_preferences"),
                )
            if action == "delete":
                return developer_profile.delete_profile(
                    self.repo,
                    profile_id=profile_id,
                )
            if action in {"recover", "recover_profiles"}:
                return developer_profile.recover_profiles(self.repo)
            if action in {"reverse", "reverse_profile"}:
                return developer_profile.reverse_profile(
                    self.repo,
                    message["receipt_id"],
                    expected_revision=message.get("expected_revision"),
                )
            raise ControllerError(f"Unknown developer_profile action: {action}")
        except developer_profile.DeveloperProfileError as error:
            raise ControllerError(str(error)) from error

    def _read_developer_profile(self, action, profile_id) -> dict:
        from anisguard.core import developer_profile

        if action == "list":
            return {
                "success": True,
                "profiles": developer_profile.list_profiles(self.repo),
                "active_profile": developer_profile.get_active_profile(self.repo),
            }
        if profile_id:
            prof = developer_profile.get_profile(self.repo, profile_id)
            if prof is None:
                raise ControllerError(f"Developer profile '{profile_id}' not found")
            return {"success": True, "profile": prof}
        return {
            "success": True,
            "profile": developer_profile.get_active_profile(self.repo),
        }

    def _refresh_native(
        self, *, deadline: float | None = None, preserve_previous: bool = True
    ) -> dict:
        previous = self.native
        lifecycle_deadline = time.perf_counter() + 60
        if deadline is not None:
            lifecycle_deadline = min(lifecycle_deadline, deadline)

        def remaining() -> float:
            allowance = lifecycle_deadline - time.perf_counter()
            if allowance <= 0:
                raise TimeoutError("No request time remains for source-index refresh")
            return allowance

        def shutdown_deadline() -> float | None:
            # Engine scheduling uses perf_counter; native transport/cleanup use
            # monotonic time. Convert the lifecycle remainder at each boundary.
            return time.monotonic() + (lifecycle_deadline - time.perf_counter())

        if not preserve_previous:
            previous.close()
        source_snapshot = getattr(self, "use_source_snapshot", False)
        replacement = NativeEvidence(
            self.binary,
            self.repo,
            timeout=remaining(),
            cleanup_deadline=shutdown_deadline(),
            **({"use_source_snapshot": source_snapshot} if source_snapshot else {}),
        )
        try:
            remaining()
        except TimeoutError:
            replacement.close(cleanup_deadline=shutdown_deadline())
            raise
        except Exception:
            replacement.close(cleanup_deadline=shutdown_deadline())
            raise
        # Native startup includes the complete current-source index build.
        replacement.timeout = 60
        self.native = replacement
        previous.close(cleanup_deadline=shutdown_deadline())
        self.startup_ms = replacement.startup_ms
        self._invalidate_derived()

    def close(self) -> None:
        self.native.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class RemoteController:
    """MCP/JSONL forwarding to one repository-owned persistent Unix engine."""

    def __init__(self, repo: Path, path: Path):
        if not repo.is_absolute() or repo.resolve() != repo or repo.is_symlink():
            raise ControllerError("Remote controller requires exact repository scope")
        self.repo = repo
        self.path = scoped_path(repo, str(path))
        info = self.path.stat()
        if not self.path.is_socket() or (
            hasattr(os, "getuid") and info.st_uid != os.getuid()
        ):
            raise ControllerError("Controller socket must belong to the current user")

    def dispatch(self, message: dict) -> dict:
        payload = (json.dumps(message, allow_nan=False) + "\n").encode()
        if len(payload) > MAX_MESSAGE:
            raise ControllerError("Remote controller message exceeds allowance")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(65)
            connection.connect(str(self.path))
            connection.sendall(payload)
            with connection.makefile("rb") as reader:
                response = reader.readline(8 * 1024 * 1024 + 1)
            if not response.endswith(b"\n") or len(response) > 8 * 1024 * 1024:
                raise ControllerError("Remote controller response exceeds allowance")
            result = json.loads(response)
            if result.get("state") == "refused":
                raise ControllerError(
                    result.get("error", "Remote controller refused request")
                )
            return result

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None


def _mcp(engine: ControllerEngine, message: dict) -> dict | None:
    if not isinstance(message, dict):
        raise ControllerError("MCP message must be an object")
    identity = message.get("id")
    method = message.get("method")
    if identity is None:
        return None
    if method == "initialize":
        result = {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {
                "name": "anisguard-experimental-controller",
                "version": "2.0.0",
            },
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {
            "tools": [
                {
                    "name": "controller",
                    "description": (
                        "Explicit-handle experimental controller. Open a conversation, "
                        "configure, then run. No production adoption."
                    ),
                    "inputSchema": {
                        "type": "object",
                        "properties": {"op": {"type": "string"}},
                        "required": ["op"],
                        "additionalProperties": True,
                    },
                }
            ]
        }
    elif method == "tools/call":
        params = message.get("params", {})
        if not isinstance(params, dict):
            return {
                "jsonrpc": "2.0",
                "id": identity,
                "error": {
                    "code": -32602,
                    "message": "tools/call params must be an object",
                },
            }
        if params.get("name") != "controller":
            raise ControllerError("Unknown experimental MCP tool")
        result = {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(engine.dispatch(params.get("arguments", {}))),
                }
            ]
        }
    else:
        return {
            "jsonrpc": "2.0",
            "id": identity,
            "error": {"code": -32601, "message": "Unknown method"},
        }
    return {"jsonrpc": "2.0", "id": identity, "result": result}


def serve_lines(engine: ControllerEngine, reader, writer, *, mcp: bool = False) -> None:
    while True:
        try:
            line = reader.readline(MAX_MESSAGE + 1)
        except OSError:
            return
        if not line:
            return
        message = None
        try:
            if len(line) > MAX_MESSAGE or not line.endswith(b"\n"):
                raise ControllerError(
                    "Controller message exceeds bounded line allowance"
                )
            message = json.loads(line)
            response = _mcp(engine, message) if mcp else engine.dispatch(message)
        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as error:
            response = {"state": "refused", "error": str(error)}
            if mcp:
                response = {
                    "jsonrpc": "2.0",
                    "id": message.get("id") if isinstance(message, dict) else None,
                    "error": {"code": -32602, "message": str(error)},
                }
        if response is not None:
            encoded = (json.dumps(response, allow_nan=False) + "\n").encode()
            if len(encoded) > 8 * 1024 * 1024:
                encoded = (
                    b'{"state":"refused",'
                    b'"error":"response exceeds transport allowance"}\n'
                )
            writer.write(encoded)
            writer.flush()
        if len(line) > MAX_MESSAGE or not line.endswith(b"\n"):
            return


def _unix_peer_uid_ok(client: socket.socket) -> bool:
    if not hasattr(socket, "SO_PEERCRED") or not hasattr(os, "getuid"):
        return True
    try:
        import struct

        cred = client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        _pid, uid, _gid = struct.unpack("3i", cred)
        return uid == os.getuid()
    except OSError:
        return False


def _serve_unix(engine: ControllerEngine, socket_path: Path) -> None:
    path = scoped_path(engine.repo, str(socket_path))
    if path.exists() or path.is_symlink():
        raise ControllerError("Refusing to replace an existing socket or file")
    old_umask = os.umask(0o077)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    finally:
        os.umask(old_umask)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        old_umask = os.umask(0o077)
        try:
            server.bind(str(path))
        finally:
            os.umask(old_umask)
        path.chmod(0o600)
        owned_identity = path.stat().st_ino
        server.listen(8)
        slots = threading.BoundedSemaphore(8)

        def handle_client(client):
            try:
                if not _unix_peer_uid_ok(client):
                    return
                client.settimeout(30)
                with (
                    client,
                    client.makefile("rb") as reader,
                    client.makefile("wb") as writer,
                ):
                    serve_lines(engine, reader, writer)
            except OSError:
                # Disconnection/expiry is not a successful operation.
                pass
            finally:
                slots.release()

        try:
            while True:
                client, _ = server.accept()
                if not slots.acquire(blocking=False):
                    client.close()
                    continue
                threading.Thread(
                    target=handle_client, args=(client,), daemon=True
                ).start()
        finally:
            if path.is_socket() and path.stat().st_ino == owned_identity:
                path.unlink()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--native", type=Path)
    parser.add_argument(
        "--connect",
        type=Path,
        help="Forward to an existing repository-local Unix engine",
    )
    parser.add_argument("--models", type=Path)
    parser.add_argument("--policy", type=Path)
    transport = parser.add_mutually_exclusive_group()
    transport.add_argument("--mcp", action="store_true")
    transport.add_argument(
        "--serve", type=Path, help="Explicit repository-local Unix socket"
    )
    args = parser.parse_args(argv)
    try:
        if args.connect:
            if args.native or args.models or args.policy or args.serve:
                raise ControllerError(
                    "A forwarding client cannot replace server models or native process"
                )
            with RemoteController(args.repo, args.connect) as remote:
                serve_lines(remote, sys.stdin.buffer, sys.stdout.buffer, mcp=args.mcp)
            return 0
        if not args.native:
            raise ControllerError("An explicit native binary is required for an engine")
        prepared = json.loads(args.models.read_text()) if args.models else None
        policy = json.loads(args.policy.read_text()) if args.policy else None
        if prepared and prepared.get("schema_version") == 2 and "methods" in prepared:
            if prepared.get("repo_scope") != str(args.repo):
                raise ControllerError("Foreign exported controller models")
            policy, prepared = prepared["policy"], prepared["methods"]
        with ControllerEngine(
            args.repo, args.native, methods=prepared, policy=policy
        ) as engine:
            if not args.serve:
                serve_lines(engine, sys.stdin.buffer, sys.stdout.buffer, mcp=args.mcp)
            else:
                _serve_unix(engine, args.serve)
        return 0
    except (ValueError, RuntimeError, OSError) as error:
        print(json.dumps({"state": "refused", "error": str(error)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
