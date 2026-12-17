"""Fixture evidence for experimental policy behavior, not owner acceptance."""

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from anisguard.controller import context_controller_policy as policy

SCOPE = str(Path(__file__).resolve().parents[1])


def request(text="Inspect the source", observations=None):
    return {
        "schema_version": 1,
        "request_id": "fixture",
        "repo_scope": SCOPE,
        "text": text,
        "project_purpose": "Preserve useful personal context",
        "observations": observations or [],
        "constraints": ["experimental only"],
    }


def observation(identity, text, kind="preference", **extra):
    return {
        "id": identity,
        "text": text,
        "kind": kind,
        "repo_scope": SCOPE,
        "reviewed": True,
        "revision": 1,
        "evidence_refs": [{"path": "AGENTS.md", "line_start": 1}],
        **extra,
    }


def example(identity="base", requirements=None, features=None, **extra):
    return {
        "id": identity,
        "family": "fixture-family",
        "reviewed": True,
        "features": features if features is not None else {"asks_action": True},
        "requirements": requirements
        if requirements is not None
        else ["current_source"],
        "provenance": {"kind": "fixture", "reviewer": "fixture-reviewer"},
        **extra,
    }


@pytest.fixture
def store(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    target = repo / "policy-store"
    policy.init_policy_store(target, str(repo), [example()])
    return repo, target


def preview(store, **extra):
    repo, target = store
    update = example("correction", ["tests"], supersedes=["base"], **extra)
    return policy.preview_policy_update(
        target, str(repo), [update], "fixture correction"
    )


def apply(store, receipt):
    repo, target = store
    return policy.apply_policy_update(
        target,
        str(repo),
        receipt["receipt_id"],
        receipt["ack_sha256"],
        "fixture-reviewer",
        "fixture",
    )


def rollback(store, receipt):
    repo, target = store
    return policy.rollback_policy_update(
        target,
        str(repo),
        receipt["receipt_id"],
        receipt["post_sha256"],
        "fixture-reviewer",
        "fixture",
    )


def test_literal_features_and_multisurface_requirements():
    features = policy.extract_features(
        request("Debug the live client's saved settings and fix source tests")
    )
    assert all(
        features[key]
        for key in (
            "debugging",
            "asks_live",
            "asks_settings",
            "asks_tests",
            "asks_action",
            "asks_source",
        )
    )
    assert set(policy.predict_requirements(features)) == {
        "current_source",
        "saved_settings",
        "runtime_adoption",
        "task_state",
        "tests",
    }
    assert features["exception_applies"] is None


@pytest.mark.parametrize(
    ("prompt", "asks_source", "asks_settings"),
    [
        ("Report the exact active task and saved next action.", False, False),
        ("Report the current task and saved owner next action.", False, False),
        ("Show the saved next action and the saved settings.", False, True),
        ("Report the saved next action and explain engine.py.", True, False),
    ],
)
def test_saved_next_action_keeps_task_source_and_settings_distinct(
    prompt, asks_source, asks_settings
):
    features = policy.extract_features(request(prompt))
    assert features["asks_source"] is asks_source
    assert features["asks_settings"] is asks_settings
    assert ("saved_settings" in policy.predict_requirements(features)) is asks_settings


def test_named_file_locator_requests_current_source_without_source_cue_words():
    features = policy.extract_features(request("Explain engine.py:105"))
    assert features["asks_source"] is True
    assert "current_source" in policy.predict_requirements(features)


def test_negated_action_and_test_constraints_do_not_mask_source_question():
    value = request(
        "Where is the MCP initialize request handled, and what does its response "
        "contain? Give a concise answer with file and line references. "
        "Do not change files or run tests."
    )
    features = policy.extract_features(value)

    assert features["asks_source"] is True
    assert features["asks_action"] is False
    assert features["asks_tests"] is False
    assert features["phase"] is None
    assert policy.predict_requirements(features) == ["current_source"]

    positive = policy.extract_features(
        request("Where is the handler implemented? Fix it and add a regression test.")
    )
    assert positive["asks_source"] is True
    assert positive["asks_action"] is True
    assert positive["asks_tests"] is True


def test_non_negating_prefaces_do_not_hide_later_positive_action_or_test_cues():
    for text in (
        "Without delay, run tests.",
        "Without delay run tests.",
        "Avoid extra detail, fix the bug.",
        "Avoid extra detail and fix the bug.",
    ):
        features = policy.extract_features(request(text))
        assert features["asks_action"] is True, text
        if "tests" in text:
            assert features["asks_tests"] is True, text

    without_tests = policy.extract_features(request("Without running tests."))
    assert without_tests["asks_tests"] is False


@pytest.mark.parametrize(
    "text,asks_tests",
    [
        ("Build the app without regression tests.", False),
        ("Without regression tests, build the app.", False),
        ("Build the app without extra validation tests.", False),
        ("Build the app without any additional regression tests.", False),
        ("Build the app without running the regression tests.", False),
        ("Without delay run regression tests.", True),
        ("Without hesitation check the tests.", True),
        ("Without further ado run tests.", True),
        ("Check settings and update documentation except do not run tests.", False),
        ("Check settings and update docs except do not run regression tests.", False),
    ],
)
def test_without_scope_preserves_modified_test_constraints(text, asks_tests):
    assert policy.extract_features(request(text))["asks_tests"] is asks_tests


def test_each_file_locator_question_cue_is_independently_recognized():
    assert (
        policy.extract_features(request("Where is the initialize request handled?"))[
            "asks_source"
        ]
        is True
    )
    assert (
        policy.extract_features(request("Give file and line references."))[
            "asks_source"
        ]
        is True
    )
    assert (
        policy.extract_features(request("Which file contains the initialize handler?"))[
            "asks_source"
        ]
        is True
    )


def test_planning_current_turn_overrides_old_phase_and_preserves_original():
    value = request(
        "Research only; do not implement that approach",
        [
            observation("old-phase", "implementation", "task_phase"),
            observation("old-goal", "Implement the broad replacement", "goal"),
        ],
    )
    features = policy.extract_features(value)
    interpretations = policy.interpret(value, features)
    assert features["phase"] == "planning"
    assert features["planning_only"] is True and features["asks_action"] is False
    assert interpretations[0]["text"] == value["text"]
    assert interpretations[0]["project_purpose"] == value["project_purpose"]
    assert interpretations[0]["constraints"] == ["experimental only"]
    assert any(
        item["text"] == "Implement the broad replacement"
        for item in interpretations[1:]
    )


def test_reviewed_exact_scope_only_and_unknown_condition_is_not_false():
    value = request(
        "Use that approach",
        [
            observation(
                "foreign", "Foreign correction", "correction", repo_scope="/other"
            ),
            observation(
                "unreviewed", "Unreviewed correction", "correction", reviewed=False
            ),
            observation(
                "conditional",
                "Only when the owner confirms",
                "exception",
                conditions={"owner_confirmation": True},
            ),
        ],
    )
    features = policy.extract_features(value)
    assert features["correction_present"] is False
    assert features["exception_applies"] is None
    assert features["unresolved_reference"] is True
    alternatives = policy.interpret(value, features)
    assert [x["source_ids"] for x in alternatives[1:]] == [["conditional"]]
    assert alternatives[1]["applicability"] is None
    contrast = policy.contrast_check(value, features, alternatives)
    assert contrast["unresolved"][0]["observation_id"] == "conditional"
    assert contrast["gold_inputs_used"] is False


def test_phase_word_condition_and_correction_supersession():
    value = request(
        "During repair, implement a bounded fix",
        [
            observation("base", "Prefer broad replacement"),
            observation(
                "correction",
                "During repair use a narrow fix",
                "correction",
                conditions={"phase": "repair"},
                is_exception=True,
                supersedes=["base"],
            ),
        ],
    )
    features = policy.extract_features(value)
    assert features["phase"] == "repair"
    assert features["correction_present"] and features["exception_applies"]
    assert "prior_intent" in policy.predict_requirements(features)
    interpretations = policy.interpret(value, features)
    assert interpretations[0]["source_ids"] == ["correction"]
    assert (
        next(i for i in interpretations if i["id"] == "observed-base")["status"]
        == "superseded"
    )
    contrast = policy.contrast_check(value, features, interpretations)
    assert contrast["supporting_ids"] == ["correction"]
    assert contrast["contrast_ids"] == ["base"]


def test_inapplicable_correction_does_not_suppress_default():
    value = request(
        "During planning, inspect source",
        [
            observation("base", "Keep default"),
            observation(
                "correction",
                "Repair exception",
                "correction",
                is_exception=True,
                conditions={"phase": "repair"},
                supersedes="base",
            ),
        ],
    )
    features = policy.extract_features(value)
    assert features["exception_applies"] is False
    assert features["correction_present"] is False
    assert policy.interpret(value, features)[0]["source_ids"] == ["base"]


@pytest.mark.parametrize("phase,applicability", [("planning", False), (None, None)])
def test_public_observation_states_retains_unknown_and_inapplicable_lineage(
    phase, applicability
):
    text = "During planning, inspect source" if phase else "Inspect source"
    value = request(
        text,
        [
            observation("base", "Established preference"),
            observation(
                "correction",
                "Repair exception",
                "correction",
                conditions={"phase": "repair"},
                supersedes=["base"],
            ),
        ],
    )
    states = {item["id"]: item for item in policy.observation_states(value)}
    assert states["base"]["effective"] is True
    assert states["base"]["applicability"] is True
    assert states["correction"]["applicability"] is applicability
    assert states["correction"]["supersedes"] == ["base"]
    credited = [
        identity
        for identity, item in states.items()
        if item["effective"] and item["applicability"] is True
    ]
    assert credited == ["base"]


def test_public_observation_states_applies_only_reviewed_same_scope_correction():
    value = request(
        "During repair, inspect source",
        [
            observation("base", "Established preference"),
            observation(
                "correction",
                "Repair exception",
                "correction",
                conditions={"phase": "repair"},
                supersedes=["base"],
            ),
            observation(
                "foreign",
                "Foreign exception",
                "correction",
                repo_scope="/foreign",
                supersedes=["correction"],
            ),
            observation(
                "unreviewed",
                "Unreviewed exception",
                "correction",
                reviewed=False,
                supersedes=["correction"],
            ),
        ],
    )
    states = {item["id"]: item for item in policy.observation_states(value)}
    assert set(states) == {"base", "correction"}
    assert states["base"]["effective"] is False
    assert states["correction"]["effective"] is True
    assert states["correction"]["applicability"] is True


def test_unknown_and_false_conditions_are_separate_and_latest_revision_wins():
    value = request(
        "Show current source",
        [
            observation(
                "exception", "Old text", "exception", revision=1, conditions=False
            ),
            observation(
                "exception",
                "New text",
                "exception",
                revision=2,
                conditions={"phase": "repair"},
            ),
        ],
    )
    features = policy.extract_features(value)
    assert features["phase"] is None
    assert features["exception_applies"] is None
    assert policy.interpret(value, features)[1]["text"] == "New text"


@pytest.mark.parametrize(
    "conditions,expected",
    [
        ({"words_any": ["repair", "fix"]}, True),
        ({"words_all": ["repair", "client"]}, True),
        ({"words_none": ["replace"]}, True),
        ({"words_all": ["repair", "replace"]}, False),
        ({"not": {"words_any": ["replace"]}}, True),
        ({"words_any": ["repair"], "missing": True}, None),
        ({"words_any": ["replace"], "missing": True}, False),
    ],
)
def test_three_valued_condition_conjunctions(conditions, expected):
    value = request(
        "repair the client",
        [observation("x", "exception", "exception", conditions=conditions)],
    )
    assert policy.extract_features(value)["exception_applies"] is expected


def test_contrast_revisions_have_provenance_and_do_not_consume_gold():
    value = request(
        "During repair, fix it",
        [
            observation(
                "exception",
                "Repair uses the narrow path",
                "exception",
                conditions={"phase": "repair"},
            )
        ],
    )
    features = policy.extract_features(value)
    wrong = {**features, "exception_applies": None}
    result = policy.contrast_check(value, wrong, policy.interpret(value, features))
    assert result["changed_features"] == {"exception_applies": True}
    assert result["provenance"][0]["supporting_ids"] == ["exception"]
    with pytest.raises(policy.PolicyError, match="evaluation"):
        policy.extract_features({**value, "expected_requirements": ["tests"]})


def test_candidates_are_unverified_scoped_alternatives():
    value = request()
    features = policy.extract_features(value)
    result = policy.interpret(
        value,
        features,
        [
            {"id": "a", "text": "candidate", "repo_scope": SCOPE},
            {"id": "b", "text": "foreign", "repo_scope": "/other"},
        ],
    )
    assert len(result) == 2 and result[-1]["applicability"] is None
    assert result[-1]["status"] == "unverified_alternative"


def test_actual_tree_learns_conditional_conjunction_deterministically():
    examples = [
        example(
            f"case-{a}-{b}",
            ["tests", "runtime_adoption"] if a and b else [],
            {"asks_action": a, "asks_live": b},
        )
        for a in (False, True)
        for b in (False, True)
    ]
    learned = policy.fit_policy(examples, max_depth=2)
    assert "feature" in learned["tree"]
    for row in examples:
        assert policy.predict_requirements(row["features"], learned, "learned") == [
            req for req in policy.REQUIREMENTS if req in row["requirements"]
        ]
    assert learned == policy.fit_policy(examples, max_depth=2)


def test_unknown_feature_is_distinct_category_and_inference_never_trains():
    examples = [
        example("known-false", [], {"exception_applies": False}),
        example("unknown", ["prior_intent"], {"exception_applies": None}),
    ]
    learned = policy.fit_policy(examples)
    before = copy.deepcopy(learned)
    assert policy.predict_requirements(
        {"exception_applies": None}, learned, "learned"
    ) == ["prior_intent"]
    assert (
        policy.predict_requirements({"exception_applies": False}, learned, "learned")
        == []
    )
    assert policy.predict_requirements({}, learned, "learned") == ["prior_intent"]
    assert learned == before


def test_learned_policy_cannot_run_without_policy_and_rejects_corruption():
    with pytest.raises(policy.PolicyError):
        policy.predict_requirements({}, kind="learned")
    with pytest.raises(policy.PolicyError):
        policy.predict_requirements(
            {},
            {
                "kind": "multi_output_categorical_cart",
                "tree": {"requirements": ["invented"]},
            },
            "learned",
        )


@pytest.mark.parametrize(
    "mutation",
    [
        {"reviewed": False},
        {"provenance": None},
        {"family": ""},
        {"features": {"x": 1}},
        {"requirements": ["invented"]},
        {"supersedes": ["not-an-example"]},
        {"supersedes": ["base"]},
    ],
)
def test_training_refuses_unreviewed_or_invalid_examples(mutation):
    with pytest.raises(policy.PolicyError):
        policy.fit_policy([example(**mutation)])


def test_fit_preserves_but_does_not_train_superseded_correction():
    examples = [example(), example("correction", ["tests"], supersedes=["base"])]
    learned = policy.fit_policy(examples)
    assert learned["retained_example_ids"] == ["base", "correction"]
    assert learned["training_example_ids"] == ["correction"]
    assert learned["superseded_example_ids"] == ["base"]
    assert policy.predict_requirements({"asks_action": True}, learned, "learned") == [
        "tests"
    ]


def test_reviewed_preview_apply_rollback_retains_all_versions_and_exceptions(store):
    repo, target = store
    original = (target / "current.json").read_bytes()
    receipt = preview(store)
    assert (target / "current.json").read_bytes() == original
    assert receipt["status"] == "previewed"
    applied = apply(store, receipt)
    assert applied["status"] == "applied"
    assert applied["review"]["reviewer_kind"] == "fixture"
    assert applied["review"]["authenticated_human_identity"] is False
    inspected = policy.inspect_policy_store(target, str(repo))
    assert [e["id"] for e in inspected["snapshot"]["examples"]] == [
        "base",
        "correction",
    ]
    assert policy.predict_requirements(
        {"asks_action": True}, inspected["snapshot"], "learned"
    ) == ["tests"]
    assert apply(store, receipt)["status"] == "applied"
    assert rollback(store, receipt)["status"] == "rolled_back"
    assert (target / "current.json").read_bytes() == original
    assert rollback(store, receipt)["status"] == "rolled_back"
    assert len(list((target / "versions").iterdir())) == 2
    with pytest.raises(policy.PolicyError, match="applyable"):
        apply(store, receipt)


def test_correction_retains_unrelated_rare_exception(store):
    repo, target = store
    exceptional = example(
        "rare-exception", ["prior_intent"], {"exception_applies": True}
    )
    first = policy.preview_policy_update(
        target, str(repo), [exceptional], "preserve rare case"
    )
    apply(store, first)
    receipt = preview(store)
    apply(store, receipt)
    snapshot = policy.inspect_policy_store(target, str(repo))["snapshot"]
    assert snapshot["policy"]["retained_example_ids"] == [
        "base",
        "rare-exception",
        "correction",
    ]
    assert "rare-exception" in snapshot["policy"]["training_example_ids"]
    assert policy.predict_requirements(
        {"exception_applies": True}, snapshot, "learned"
    ) == ["prior_intent"]


def test_wrong_scope_and_path_escape_refused(store, tmp_path):
    repo, target = store
    wrong = tmp_path / "other"
    wrong.mkdir()
    with pytest.raises(policy.PolicyError, match="inside"):
        policy.inspect_policy_store(target, str(wrong))
    with pytest.raises(policy.PolicyError, match="inside"):
        policy.init_policy_store(tmp_path / "escape", str(repo), [example()])
    with pytest.raises(policy.PolicyError):
        policy.inspect_policy_store(target, str(repo / ".."))
    with pytest.raises(policy.PolicyError, match="example scope"):
        policy.preview_policy_update(
            target,
            str(repo),
            [example("foreign", repo_scope="/foreign")],
            "foreign correction",
        )


def test_symlink_store_ancestor_and_payload_refused(store):
    repo, target = store
    alias = repo / "alias"
    alias.symlink_to(target, target_is_directory=True)
    with pytest.raises(policy.PolicyError, match="symlink"):
        policy.inspect_policy_store(alias, str(repo))
    current = target / "current.json"
    original = target / "original-current.json"
    current.rename(original)
    current.symlink_to(original)
    with pytest.raises(policy.PolicyError, match="symlink"):
        policy.inspect_policy_store(target, str(repo))


def test_init_preserves_existing_mixed_material(store):
    repo, target = store
    (target / "user-note.txt").write_text("preserve me")
    before = (target / "current.json").read_bytes()
    with pytest.raises(policy.PolicyError, match="existing"):
        policy.init_policy_store(target, str(repo), [example("other")])
    assert (target / "user-note.txt").read_text() == "preserve me"
    assert (target / "current.json").read_bytes() == before


def test_apply_requires_exact_ack_and_reviewer(store):
    repo, target = store
    receipt = preview(store)
    with pytest.raises(policy.PolicyError, match="acknowledgement"):
        policy.apply_policy_update(
            target,
            str(repo),
            receipt["receipt_id"],
            "wrong",
            "fixture-reviewer",
            "fixture",
        )
    with pytest.raises(policy.PolicyError, match="reviewer"):
        policy.apply_policy_update(
            target,
            str(repo),
            receipt["receipt_id"],
            receipt["ack_sha256"],
            "",
            "fixture",
        )


def test_mutation_drift_refusal_for_stale_preview_and_rollback(store):
    repo, target = store
    stale = preview(store)
    other = policy.preview_policy_update(
        target, str(repo), [example("other", ["saved_settings"])], "different update"
    )
    apply(store, other)
    with pytest.raises(policy.PolicyError, match="drift"):
        apply(store, stale)
    newer = policy.preview_policy_update(
        target, str(repo), [example("newer", ["runtime_adoption"])], "newer update"
    )
    apply(store, newer)
    with pytest.raises(policy.PolicyError, match="drift"):
        rollback(store, other)


def test_receipt_and_policy_corruption_fail_closed(store):
    repo, target = store
    receipt = preview(store)
    path = target / "receipts" / (receipt["receipt_id"] + ".json")
    damaged = json.loads(path.read_text())
    damaged["reason"] = "changed after preview"
    path.write_text(json.dumps(damaged))
    with pytest.raises(policy.PolicyError, match="hash mismatch"):
        apply(store, receipt)
    (target / "current.json").write_text("{broken")
    with pytest.raises(policy.PolicyError, match="corrupt"):
        policy.inspect_policy_store(target, str(repo))


@pytest.mark.parametrize("operation", ["apply", "rollback"])
@pytest.mark.parametrize("interruption", ["before_current", "after_current"])
def test_interrupted_mutations_recover_with_preimage_and_pending_receipt(
    store, monkeypatch, operation, interruption
):
    repo, target = store
    receipt = preview(store)
    if operation == "rollback":
        apply(store, receipt)
    original_write = policy._atomic_write
    armed = True

    def interrupt(path, raw):
        nonlocal armed
        if armed and Path(path).name == "current.json":
            armed = False
            if interruption == "after_current":
                original_write(path, raw)
            raise OSError("fixture interrupted write")
        original_write(path, raw)

    monkeypatch.setattr(policy, "_atomic_write", interrupt)
    function = apply if operation == "apply" else rollback
    with pytest.raises(OSError, match="interrupted"):
        function(store, receipt)
    saved = json.loads(
        (target / "receipts" / (receipt["receipt_id"] + ".json")).read_text()
    )
    assert saved["status"] == ("applying" if operation == "apply" else "rolling_back")
    assert (target / "versions" / (receipt["base_version"] + ".json")).exists()
    monkeypatch.setattr(policy, "_atomic_write", original_write)
    assert function(store, receipt)["status"] == (
        "applied" if operation == "apply" else "rolled_back"
    )
    policy.inspect_policy_store(target, str(repo))


def test_atomic_staging_failure_preserves_target_and_removes_only_own_stage(
    tmp_path, monkeypatch
):
    target = tmp_path / "target.json"
    target.write_bytes(b"prior")
    unrelated = tmp_path / ".policy-stage-owner-data"
    unrelated.write_text("preserve")

    def fail_replace(*_args):
        raise OSError("fixture replace failure")

    monkeypatch.setattr(policy.os, "replace", fail_replace)
    with pytest.raises(OSError):
        policy._atomic_write(target, b"next")
    assert target.read_bytes() == b"prior"
    assert unrelated.read_text() == "preserve"
    assert set(tmp_path.iterdir()) == {target, unrelated}


@pytest.mark.parametrize("interruption", ["before_current", "after_current"])
def test_interrupted_initialization_resumes_only_matching_owned_snapshot(
    tmp_path, monkeypatch, interruption
):
    repo = tmp_path / "repo"
    repo.mkdir()
    target = repo / "policy"
    original_write = policy._atomic_write
    armed = True

    def interrupt(path, raw):
        nonlocal armed
        if armed and Path(path).name == "current.json":
            armed = False
            if interruption == "after_current":
                original_write(path, raw)
            raise OSError("fixture interrupted initialization")
        original_write(path, raw)

    monkeypatch.setattr(policy, "_atomic_write", interrupt)
    with pytest.raises(OSError, match="interrupted"):
        policy.init_policy_store(target, str(repo), [example()])
    receipt = json.loads((target / "receipts" / "init.json").read_text())
    assert receipt["status"] == "pending"
    monkeypatch.setattr(policy, "_atomic_write", original_write)
    with pytest.raises(policy.PolicyError, match="existing"):
        policy.init_policy_store(target, str(repo), [example("different")])
    assert (
        policy.init_policy_store(target, str(repo), [example()])["status"]
        == "initialized"
    )
    policy.inspect_policy_store(target, str(repo))


def test_competing_operation_lock_refuses(store):
    repo, target = store
    with policy._store_lock(target):
        with pytest.raises(policy.PolicyError, match="another"):
            preview(store)


def test_cli_real_init_preview_apply_inspect_rollback(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    target = repo / "policy"
    examples_path = repo / "examples.json"
    examples_path.write_text(json.dumps([example()]))
    module = str(Path(policy.__file__))

    def command(*args):
        result = subprocess.run(
            [
                sys.executable,
                module,
                *args,
                "--repo",
                str(repo),
                "--store",
                str(target),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(result.stdout)

    assert command("init", "--examples", str(examples_path))["status"] == "initialized"
    examples_path.write_text(
        json.dumps([example("correction", ["tests"], supersedes=["base"])])
    )
    receipt = command(
        "preview", "--examples", str(examples_path), "--reason", "fixture correction"
    )
    args = (
        "--receipt",
        receipt["receipt_id"],
        "--reviewer",
        "fixture-reviewer",
        "--reviewer-kind",
        "fixture",
    )
    assert (
        command("apply", *args, "--ack-sha256", receipt["ack_sha256"])["status"]
        == "applied"
    )
    assert command("inspect")["snapshot"]["policy"]["training_example_ids"] == [
        "correction"
    ]
    assert (
        command("rollback", *args, "--ack-sha256", receipt["post_sha256"])["status"]
        == "rolled_back"
    )
