from __future__ import annotations

import hashlib
import json
import os
from types import SimpleNamespace

import pytest

from anisguard.platform import guided_journey
from scripts import export_public_source, generate_capability_docs


def test_source_profile_keeps_other_validation_and_omits_private_programme():
    ledger = json.loads(
        generate_capability_docs.LEDGER_PATH.read_text(encoding="utf-8")
    )
    source = export_public_source.derive_ledger(
        json.dumps(ledger).encode(), "4e2656aa35a6696d0b324d958a531e02bb96f84e"
    )
    projected = json.loads(source)
    generate_capability_docs.validate(projected)
    todo = generate_capability_docs.render_todo(projected)
    capabilities = generate_capability_docs.render_capabilities(projected)
    register = generate_capability_docs.render_document_register(projected)
    assert "does not include the private owner programme" in todo
    assert "completion count" in todo
    assert "Owner completion contract" not in todo
    assert "Owner-only recovery and acceptance records are omitted" in capabilities
    assert "remains byte-preserved under" not in capabilities
    assert "Private history, receipts, diaries" in register
    assert "Omitted records are not available as evidence" in register
    canonical = json.loads(
        generate_capability_docs.LEDGER_PATH.read_text(encoding="utf-8")
    )
    canonical.pop("source_export", None)
    assert "Recovery evidence remains byte-preserved" in "\n".join(
        generate_capability_docs.render_canonical_build_overview(canonical)
    )
    assert "completion_programme" not in projected
    assert all("closure_receipt" not in task for task in projected["tasks"])
    projected["tasks"][0]["closure_receipt"] = "private-close.json"
    with pytest.raises(ValueError, match="private programme fields"):
        generate_capability_docs.validate_source_export(
            projected, {task["id"] for task in projected["tasks"]}
        )


def test_source_marker_rejects_extra_fields_and_invalid_commit():
    ledger = json.loads(
        generate_capability_docs.LEDGER_PATH.read_text(encoding="utf-8")
    )
    ledger["source_export"] = {
        "schema_version": 1,
        "kind": "developer_source",
        "owner_programme": "omitted_private",
        "acceptance_evidence": "not_distributed",
        "source_commit": "bad",
        "extra": True,
    }
    ledger.pop("completion_programme", None)
    with pytest.raises(ValueError, match="strict developer-source schema"):
        generate_capability_docs.validate_source_export(
            ledger, {t["id"] for t in ledger["tasks"]}
        )


def test_exporter_redactions_are_exact_and_ordered():
    source = b"owner-token owner-token owner"
    redacted, records = export_public_source.redact_bytes(
        source,
        [
            {"from": "owner-token", "to": "example-token"},
            {"from": "owner", "to": "example"},
        ],
    )
    assert redacted == b"example-token example-token example"
    assert [record["occurrences"] for record in records] == [2, 1]
    assert export_public_source.contains_forbidden_marker(
        b"ExampleUser", ["exampleuser"]
    )
    assert not export_public_source.contains_forbidden_marker(
        b"SAMPLE", ["exampleuser"]
    )


def test_machine_paths_are_normalized_only_when_explicitly_applied():
    normalized, operations = export_public_source.normalize_machine_paths(
        b"/home/example/workspace-shield/server.py file:///home/example/.config/client.toml"
    )
    assert normalized == (
        b"/path/to/your/checkout/server.py "
        b"file:///path/to/your/home/.config/client.toml"
    )
    assert [item["occurrences"] for item in operations] == [1, 1]
    # Idempotence and preservation of regexes / PowerShell env placeholders.
    preserved = (
        b"file:///path/to/your/home/.config/client.toml "
        b'r"(/home/|/Users/|C:\\\\Users\\\\)[^/]+", '
        rb'$targetDir = "C:\Users\$env:USERNAME"'
    )
    assert export_public_source.normalize_machine_paths(preserved) == (preserved, [])
    assert export_public_source._normalize_non_derived_paths(
        "tests/test_public_artifacts.py", b'{"root": "/home/alice/project"}'
    ) == (b'{"root": "/home/alice/project"}', [])


def test_exported_instruction_and_book_views_disclose_omitted_authority():
    instructions = (
        "## Change discipline\n\n"
        "- This worktree may contain unrelated user changes.\n"
        "  Do not reset or delete.\n"
        "  Global configuration changes must belong to the current owner-auth"
        "orized programme.\n"
        "- Current owner authorization (23 October 2026): complete the person"
        "al build.\n"
        "- Start from the affected entry point and its focused tests.\n"
    ).encode()
    projected, changes = export_public_source.project_instructions(
        "AGENTS.md", instructions
    )
    assert b"no standing owner authorization" in projected.lower()
    assert b"23 October 2026" not in projected
    assert changes
    book = (
        "## 1. Current position and evidence\n\n"
        "Private acceptance counts are 9.\n\n"
        "## 2. Architecture and what remains to prove\n\n"
        "Portable design notes.\n"
    ).encode()
    projected_book, _ = export_public_source.project_book_status(
        "docs/ANISGUARD_SYSTEM_BOOK_AND_AUDIT.md",
        book,
        "4e2656aa35a6696d0b324d958a531e02bb96f84e",
    )
    assert b"Private acceptance counts are 9" not in projected_book
    assert b"## 2. Architecture and what remains to prove" in projected_book


def test_exporter_omits_private_roots_and_allows_only_curated_skill_files():
    assert export_public_source.is_included(".codex/config.toml")[0] is False
    assert export_public_source.is_included(".vscode/mcp.json")[0] is False
    assert export_public_source.is_included(".agents/memory/core_memory.md")[0] is False
    assert (
        export_public_source.is_included(".agents/agents/native-mcp-engineer/agent.md")[
            0
        ]
        is True
    )
    assert (
        export_public_source.is_included(".agents/skills/clear-context/SKILL.md")[0]
        is True
    )
    assert export_public_source.is_included("tests/test_progress_docs.py")[0] is True


def test_source_export_build_programme_reports_private_acceptance_unavailable(tmp_path):
    ledger = {
        "source_export": {
            "schema_version": 1,
            "kind": "developer_source",
            "owner_programme": "omitted_private",
            "acceptance_evidence": "not_distributed",
            "source_commit": "4e2656aa35a6696d0b324d958a531e02bb96f84e",
        },
        "tasks": [],
    }
    (tmp_path / "capability_ledger.json").write_text(json.dumps(ledger))
    result = guided_journey.build_programme(tmp_path)
    assert result["success"] is False
    assert result["status"] == "unavailable_private_owner_programme"
    assert "omitted from this developer-source export" in result["error"]
    assert "tasks" not in result
    ledger["tasks"] = [{"id": "T1", "closure_receipt": "private-close.json"}]
    (tmp_path / "capability_ledger.json").write_text(json.dumps(ledger))
    with pytest.raises(ValueError, match="private programme fields"):
        guided_journey.build_programme(tmp_path)


def test_exporter_rejects_unsafe_and_replacement_paths(tmp_path):
    with pytest.raises(ValueError, match="unsafe"):
        export_public_source.safe_relative("../outside")
    existing = tmp_path / "candidate"
    existing.mkdir()
    with pytest.raises(FileExistsError, match="refusing to replace"):
        export_public_source.create_export(existing, tmp_path / "no-map.json", [])


def _export_fixture(tmp_path, files, substitutions=()):
    source = tmp_path / "source"
    source.mkdir()
    for relative, content in files.items():
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    redactions = tmp_path / "redactions.json"
    redactions.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "substitutions": list(substitutions),
                "forbidden_markers": [],
            }
        ),
        encoding="utf-8",
    )
    return source, redactions


def test_empty_substitution_policy_is_identity():
    original = b"unaltered public source"
    assert export_public_source.redact_bytes(original, []) == (original, [])


def test_native_exclusion_projection_keeps_legacy_name_by_fingerprint():
    source = (
        b"static const std::set<std::string> excludedFiles = {\n"
        b'    "private-guide.md",\n'
        b'    "generic-guide.md",\n'
        b"    };\n"
    )
    derived = (
        b"static const std::set<std::string> excludedFiles = {\n"
        b'    "generic-guide.md",\n'
        b"    };\n"
        b"    if (excludedFiles.count(lowerFilename) > 0) {\n"
        b"        return true;\n"
        b"    }\n"
    )
    output, transformations = export_public_source.preserve_legacy_exclusions(
        source, derived, [{"from": "private-guide", "to": "generic-guide"}]
    )
    legacy_hash = hashlib.sha256(b"private-guide.md").hexdigest().encode()
    assert legacy_hash in output
    assert b"private-guide.md" not in output
    assert b'"generic-guide.md"' in output
    assert transformations == [
        {"kind": "preserved_legacy_exclusion_fingerprints", "rules": 1}
    ]


def test_private_owner_acceptance_is_projected_and_refused_if_reintroduced():
    ledger = json.loads(
        generate_capability_docs.LEDGER_PATH.read_text(encoding="utf-8")
    )
    ledger["capabilities"][0]["owner_acceptance"] = {
        "evidence": "PRIVATE_RECORD_SENTINEL"
    }
    projected = json.loads(
        export_public_source.derive_ledger(json.dumps(ledger).encode(), "3" * 40)
    )
    assert "owner_acceptance" not in projected["capabilities"][0]
    assert b"PRIVATE_RECORD_SENTINEL" not in json.dumps(projected).encode()
    projected["capabilities"][0]["owner_acceptance"] = {"evidence": "private"}
    with pytest.raises(ValueError, match="private evidence fields"):
        generate_capability_docs.validate(projected)


def test_redacted_path_collision_refuses_before_staging_or_overwrite(
    tmp_path, monkeypatch
):
    source, redactions = _export_fixture(
        tmp_path,
        {
            "ownername.txt": "first original source",
            "publicname.txt": "second original source",
            "scripts/generate_capability_docs.py": "pass\n",
        },
        [{"from": "ownername", "to": "publicname"}],
    )
    output = tmp_path / "output"
    monkeypatch.setattr(
        export_public_source,
        "ROOT",
        source,
    )
    monkeypatch.setattr(
        export_public_source,
        "git_paths",
        lambda _root: (
            "1" * 40,
            ["ownername.txt", "publicname.txt", "scripts/generate_capability_docs.py"],
        ),
    )
    monkeypatch.setattr(
        export_public_source.tempfile,
        "mkdtemp",
        lambda **_kwargs: pytest.fail("collision must be detected before staging"),
    )
    with pytest.raises(ValueError, match="path collision"):
        export_public_source.create_export(output, redactions, [])
    assert not output.exists()


def test_redaction_map_drift_during_generation_refuses_candidate(tmp_path, monkeypatch):
    source, redactions = _export_fixture(
        tmp_path,
        {
            "source.py": "public source\n",
            "scripts/generate_capability_docs.py": "pass\n",
        },
    )
    output = tmp_path / "output"
    monkeypatch.setattr(export_public_source, "ROOT", source)
    monkeypatch.setattr(
        export_public_source,
        "git_paths",
        lambda _root: ("2" * 40, ["source.py", "scripts/generate_capability_docs.py"]),
    )

    def mutate_map(*_args, **_kwargs):
        redactions.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "substitutions": [],
                    "forbidden_markers": ["new policy"],
                }
            ),
            encoding="utf-8",
        )
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(export_public_source.subprocess, "run", mutate_map)
    with pytest.raises(ValueError, match="redaction map changed"):
        export_public_source.create_export(output, redactions, [])
    assert not output.exists()


def test_fifo_source_is_rejected_without_blocking(tmp_path):
    if not hasattr(os, "mkfifo"):
        pytest.skip("FIFO creation is unavailable on this platform")
    os.mkfifo(tmp_path / "source.fifo")
    with pytest.raises(ValueError, match="not a regular file"):
        export_public_source.read_regular_nofollow(tmp_path, "source.fifo")


def test_portable_publish_fails_closed_without_noreplace_support(tmp_path, monkeypatch):
    staging = tmp_path / "staging"
    staging.mkdir()
    (staging / "source.py").write_text("source", encoding="utf-8")
    output = tmp_path / "output"
    monkeypatch.setattr(export_public_source.sys, "platform", "portable-test")
    with pytest.raises(OSError, match="atomic no-replace"):
        export_public_source.rename_new_directory(staging, output)
    assert not output.exists()
    assert (staging / "source.py").read_text(encoding="utf-8") == "source"


def test_portable_publish_never_removes_existing_user_data(tmp_path, monkeypatch):
    staging = tmp_path / "staging"
    staging.mkdir()
    output = tmp_path / "output"
    output.mkdir()
    user_file = output / "user-file.txt"
    user_file.write_text("user material", encoding="utf-8")
    monkeypatch.setattr(export_public_source.sys, "platform", "portable-test")
    with pytest.raises(OSError, match="atomic no-replace"):
        export_public_source.rename_new_directory(staging, output)
    assert user_file.read_text(encoding="utf-8") == "user material"


def test_manifest_final_output_hashes_match_regenerated_views(tmp_path, monkeypatch):
    generated_paths = (
        "docs/ANISGUARD_CAPABILITIES.md",
        "docs/ANISGUARD_DOCUMENT_REGISTER.md",
        "docs/ANISGUARD_MASTER_TODO.md",
    )
    files = {path: "old generated content\n" for path in generated_paths}
    files["scripts/generate_capability_docs.py"] = (
        "from pathlib import Path\n"
        + "\n".join(
            f"p=Path({path!r});"
            "p.parent.mkdir(parents=True,exist_ok=True);"
            "p.write_text('new generated content\\n')"
            for path in generated_paths
        )
        + "\n"
    )
    source, redactions = _export_fixture(tmp_path, files)
    monkeypatch.setattr(export_public_source, "ROOT", source)
    monkeypatch.setattr(
        export_public_source,
        "git_paths",
        lambda _root: ("4" * 40, list(files)),
    )
    manifest = export_public_source.create_export(tmp_path / "output", redactions, [])
    for relative in generated_paths:
        row = next(item for item in manifest["files"] if item["path"] == relative)
        final = (tmp_path / "output" / relative).read_bytes()
        assert row["output_sha256"] == hashlib.sha256(final).hexdigest()
        generated = next(
            item for item in manifest["generated_views"] if item["path"] == relative
        )
        assert generated["output_sha256"] == row["output_sha256"]
