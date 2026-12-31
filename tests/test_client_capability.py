import json

from anisguard.platform import client_capability


def _contract() -> dict:
    return {
        "schema_version": 1,
        "ledger_revision": "test",
        "generated_from": "capability_ledger.json",
        "evidence_ladder": [
            "configured",
            "process_observed",
            "protocol_responsive",
            "client_loaded",
            "build_package_provenance",
            "behavior_accepted",
        ],
        "fresh_client_acceptance_task": "T702",
        "anisguard_build": {
            "product_version": "test",
            "native_version": "test",
            "build_provenance": "test-build",
        },
        "clients": [
            {
                "id": "test",
                "label": "Test Client",
                "advertised": False,
                "adapter_state": "contract_only",
                "configuration_paths": [
                    {
                        "scope": "project",
                        "path": "{repo}/.client/mcp.json",
                        "format": "json",
                        "platforms": ["all"],
                    }
                ],
                "version_probes": [],
                "discovery_surfaces": ["Test panel"],
                "process_names": ["test-client"],
                "protocol_probe": "direct native initialize and status",
                "client_loaded_probe": "fresh client lists tools",
                "behavior_acceptance_probe": "fresh client completes one task",
                "official_sources": ["https://example.test/client"],
            }
        ],
    }


def test_generated_contract_has_all_five_required_clients():
    contract = client_capability.load_contract()
    assert {client["id"] for client in contract["clients"]} == {
        "antigravity",
        "codex",
        "vscode_copilot",
        "claude",
        "cursor",
    }
    assert contract["fresh_client_acceptance_task"] == "T702"


def test_report_detects_exact_project_binding_without_returning_contents(tmp_path):
    repo = tmp_path / "repo"
    home = tmp_path / "home"
    proc = tmp_path / "proc"
    repo.mkdir()
    home.mkdir()
    proc.mkdir()
    config = repo / ".client" / "mcp.json"
    config.parent.mkdir()
    config.write_text(
        json.dumps(
            {
                "servers": {
                    "anisguard": {
                        "command": str(repo / "gem-core"),
                        "args": ["mcp"],
                        "env": {
                            "ANISGUARD_REPO_ROOT": str(repo),
                            "SECRET_THAT_MUST_NOT_ESCAPE": "private-value",
                        },
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    contract_path = tmp_path / "contract.json"
    contract_path.write_text(json.dumps(_contract()), encoding="utf-8")

    report = client_capability.build_report(
        repo,
        home=home,
        contract_path=contract_path,
        proc_root=proc,
    )

    client = report["clients"][0]
    assert client["configured"]["state"] == "verified_exact_scope"
    assert client["process_observed"]["state"] == "not_observed"
    assert client["protocol_responsive"]["state"] == "not_tested"
    assert client["client_loaded"]["state"] == "not_tested"
    assert client["behavior_accepted"]["state"] == "not_tested"
    assert "private-value" not in json.dumps(report)


def test_invalid_and_symlinked_configuration_fail_closed(tmp_path):
    repo = tmp_path / "repo"
    home = tmp_path / "home"
    repo.mkdir()
    home.mkdir()
    target = repo / ".client" / "mcp.json"
    target.parent.mkdir()
    target.write_text("not json", encoding="utf-8")
    specification = _contract()["clients"][0]["configuration_paths"][0]

    invalid = client_capability._probe_config_path(specification, repo, home)
    assert invalid["state"] == "invalid"

    target.unlink()
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    target.symlink_to(outside)
    refused = client_capability._probe_config_path(specification, repo, home)
    assert refused["state"] == "symlink_refused"


def test_unrelated_or_nested_basename_does_not_prove_runtime_identity(tmp_path):
    repo = tmp_path / "anisguard-repo"
    repo.mkdir()
    for command in ("/tmp/unrelated/gem-core", "bin/gem-core"):
        evidence = client_capability._entry_evidence(
            [
                (
                    "anisguard",
                    {
                        "command": command,
                        "args": ["mcp"],
                        "env": {"ANISGUARD_REPO_ROOT": str(repo)},
                    },
                )
            ],
            repo=repo,
            path_scope="project",
        )

        assert evidence["repository_scope"] == "exact"
        assert evidence["runtime"] == "not_observed"


def test_vscode_workspace_marker_is_exact_project_scope(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    entry = {
        "command": "${workspaceFolder}/gem-core",
        "env": {"ANISGUARD_REPO_ROOT": "${workspaceFolder}"},
    }

    evidence = client_capability._entry_evidence(
        [("anisguard", entry)], repo=repo, path_scope="project"
    )

    assert evidence["repository_scope"] == "exact"
    assert evidence["runtime"] == "matches_repository"


def test_process_probe_returns_only_bounded_identity_fields(tmp_path):
    process = tmp_path / "123"
    process.mkdir()
    (process / "comm").write_text("test-client\n", encoding="utf-8")
    client = _contract()["clients"][0]

    observed = client_capability._probe_processes(client, tmp_path)

    assert observed["state"] == "observed"
    assert observed["processes"] == [
        {"pid": 123, "name": "test-client", "executable": None}
    ]
    assert "args" not in json.dumps(observed)
