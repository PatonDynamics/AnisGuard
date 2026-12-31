from anisguard.platform.context_estimator import (
    context_budget,
    estimate_repository_context,
)
from anisguard_contract import (
    EVIDENCE_PACKET_DEFAULT_PERCENT,
    EVIDENCE_PACKET_OUTER_ENVELOPE_ALLOWANCE_BYTES,
    EVIDENCE_PACKET_PROFILES,
)


def test_context_budget_consumes_every_generated_profile_boundary():
    for profile in EVIDENCE_PACKET_PROFILES:
        for percent in (profile["range_min"], profile["range_max"]):
            budget = context_budget(percent)

            assert budget["profile"] == profile["id"]
            assert budget["mode"] == profile["label"]
            assert budget["max_bytes"] == profile["max_bytes"]
            assert budget["max_focus_files"] == profile["max_files"]
            assert budget["max_candidates"] == profile["max_candidates"]
            assert budget["max_lines"] == profile["max_lines"]
            assert budget["envelope_allowance_bytes"] == (
                EVIDENCE_PACKET_OUTER_ENVELOPE_ALLOWANCE_BYTES
            )
            assert budget["max_response_bytes"] == (
                profile["max_bytes"] + EVIDENCE_PACKET_OUTER_ENVELOPE_ALLOWANCE_BYTES
            )


def test_repository_estimate_uses_generated_default(tmp_path):
    (tmp_path / "sample.py").write_text("answer = 42\n", encoding="utf-8")

    estimate = estimate_repository_context(tmp_path)
    expected = context_budget(EVIDENCE_PACKET_DEFAULT_PERCENT)

    assert estimate["evidence_packet_budget"] == expected
    assert estimate["potential_context_delta"]["lower"] == 0
