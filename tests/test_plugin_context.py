import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from anisguard.platform import plugin_context
from anisguard.platform.plugin_context import (
    ADAPTER_MAP_VERSION,
    adapter_map,
    inventory,
)


def test_adapter_map_versions_named_clients_and_marks_unknown_legacy():
    mapping = adapter_map()

    assert mapping["adapter_map_version"] == ADAPTER_MAP_VERSION
    assert mapping["read_only"] is True
    assert mapping["supported_operations"] == ["inventory"]
    assert {adapter["client"] for adapter in mapping["adapters"]} == {
        "antigravity",
        "gemini",
        "codex",
        "claude",
        "unknown",
    }
    for adapter in mapping["adapters"]:
        assert adapter["adapter_version"] == 2
        assert "compatibility" in adapter
        assert "version_probe" in adapter
    unknown = next(
        adapter for adapter in mapping["adapters"] if adapter["client"] == "unknown"
    )
    assert unknown["compatibility"] == "unknown_requires_manual_client_profile_review"


def test_shared_contract_is_inventory_only_and_owns_all_limits():
    contract = json.loads(plugin_context.CONTRACT_PATH.read_text(encoding="utf-8"))

    assert contract["read_only"] is True
    assert contract["supported_operations"] == ["inventory"]
    assert contract["limits"] == {
        "max_items": plugin_context.MAX_ITEMS,
        "metadata_bytes_per_file": plugin_context.MAX_METADATA_BYTES,
        "hash_bytes_per_file": plugin_context.MAX_HASH_BYTES,
        "directory_children_per_item": plugin_context.MAX_DIRECTORY_CHILDREN,
        "collision_groups": plugin_context.MAX_COLLISION_GROUPS,
        "traversal_depth": plugin_context.MAX_TRAVERSAL_DEPTH,
    }
    assert adapter_map() == {
        key: contract[key]
        for key in (
            "schema",
            "adapter_map_version",
            "read_only",
            "supported_operations",
            "deferred_operations",
            "catalog_states",
            "provenance_classes",
            "adapters",
        )
    }


def test_inventory_is_metadata_only_and_never_claims_client_acceptance(tmp_path):
    profile = tmp_path / "profile"
    plugin = profile / ".gemini" / "extensions" / "demo"
    plugin.mkdir(parents=True)
    (plugin / "gemini-extension.json").write_text(
        json.dumps(
            {"name": "demo-plugin", "version": "1.2.3", "description": "Short metadata"}
        ),
        encoding="utf-8",
    )
    (profile / ".gemini" / "skills" / "reviewer").mkdir(parents=True)
    secret_like_rule = profile / ".gemini" / "GEMINI.md"
    secret_like_rule.write_text(
        "private instruction body must not be returned", encoding="utf-8"
    )
    (profile / ".codex").mkdir(parents=True)
    (profile / ".codex" / "config.toml").write_text(
        "[mcp_servers.demo]\ncommand = 'demo-mcp'\n",
        encoding="utf-8",
    )
    (profile / ".plugins" / "old-layout").mkdir(parents=True)

    before = secret_like_rule.read_text(encoding="utf-8")
    result = inventory(profile)

    assert result["read_only"] is True
    assert result["adapter_map"]["adapter_map_version"] == ADAPTER_MAP_VERSION
    assert result["mutations_available"] is False
    assert result["fresh_client_discovery"] == "not_tested"
    assert result["client_acceptance"] == "not_tested"
    assert result["catalog_summary"]["state_counts"]["unknown"] == 1
    assert secret_like_rule.read_text(encoding="utf-8") == before
    rendered = json.dumps(result)
    assert "private instruction body must not be returned" not in rendered

    plugin_item = next(item for item in result["items"] if item["name"] == "demo")
    assert plugin_item["item_type"] == "plugin"
    assert plugin_item["manifest_name"] == "demo-plugin"
    assert plugin_item["manifest_version"] == "1.2.3"
    assert plugin_item["catalogue_metadata"]["fields"]["description"]["value"] == (
        "Short metadata"
    )
    codex_config = next(
        item for item in result["items"] if item["path"].endswith(".codex/config.toml")
    )
    assert codex_config["declared_components"] == [
        {"item_type": "mcp_server", "name": "demo"}
    ]
    assert any(
        item["item_type"] == "skill" and item["name"] == "reviewer"
        for item in result["items"]
    )
    assert any(
        item["item_type"] == "unknown" and item["name"] == "old-layout"
        for item in result["items"]
    )


def test_inventory_skips_symlinked_candidate_roots(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    external = tmp_path / "external"
    external.mkdir()
    (profile / ".codex").symlink_to(external, target_is_directory=True)

    result = inventory(profile)

    codex_location = next(
        location
        for location in result["locations"]
        if location["adapter_id"] == "codex-v2" and location["role"] == "configuration"
    )
    assert codex_location["path_state"] == "symlink_skipped"
    assert not any("external" in item["path"] for item in result["items"])


def test_inventory_reports_bounded_hash_provenance_and_candidate_collisions(tmp_path):
    profile = tmp_path / "profile"
    installed_plugin = profile / ".gemini" / "config" / "plugins" / "demo"
    preserved_plugin = profile / ".gemini" / "skill_vault" / "plugins" / "demo"
    installed_plugin.mkdir(parents=True)
    preserved_plugin.mkdir(parents=True)
    manifest = json.dumps({"name": "demo-plugin", "version": "1.2.3"})
    (installed_plugin / "plugin.json").write_text(manifest, encoding="utf-8")
    (preserved_plugin / "plugin.json").write_text(manifest, encoding="utf-8")

    result = inventory(profile)

    plugins = [item for item in result["items"] if item["item_type"] == "plugin"]
    assert {item["source_role"] for item in plugins} == {
        "installed_plugins",
        "preserved_plugin_vault",
    }
    for item in plugins:
        assert item["source_path"] == item["path"]
        assert item["client"] == "antigravity"
        assert item["profile"] == "local"
        assert item["sha256"]
        assert item["hash_basis"] == "plugin_manifest"
        assert item["direct_file_count"] == 1
        assert item["directory_summary_state"] == "complete_direct_children"

    reporting = result["collision_reporting"]
    assert reporting["state"] == "candidate_only"
    assert len(reporting["duplicates"]) == 1
    assert reporting["duplicates"][0]["action"] == "review_only_no_move_or_merge"
    assert len(reporting["collision_risks"]) == 1
    assert reporting["collision_risks"][0]["normalized_name"] == "demo"
    assert (
        reporting["collision_risks"][0]["action"] == "review_only_no_selection_or_apply"
    )
    assert {item["duplicate_state"] for item in plugins} == {
        "matching_hash_and_name_candidate"
    }


def test_catalogue_classifies_fixed_roots_and_versioned_packages(tmp_path):
    profile = tmp_path / "profile"
    workspace = tmp_path / "workspace"
    paths = {
        "configured_user": profile / ".gemini/config/skills/personal",
        "installed_third_party": profile
        / ".codex/plugins/cache/openai-curated-remote/demo/1.2.3",
        "client_bundled": profile / ".codex/skills/.system/imagegen",
        "staging": profile / ".codex/plugins/.remote-plugin-install-staging/bundle",
        "preserved_historical": profile / ".gemini/skill_vault/plugins/old-plugin",
        "dormant": profile / ".gemini/skill_vault/plugins/retired.DISABLED",
        "incompatible": profile / ".gemini/skill_vault/plugins/plugins/nested-plugin",
        "unknown": profile / ".plugins/mystery",
        "active_repository": workspace / ".agents/skills/local-skill",
    }
    for path in paths.values():
        path.mkdir(parents=True)
    codex_manifest = paths["installed_third_party"] / ".codex-plugin/plugin.json"
    codex_manifest.parent.mkdir()
    codex_manifest.write_text(
        json.dumps({"name": "demo", "version": "1.2.3"}), encoding="utf-8"
    )
    (
        paths["installed_third_party"].parent / ".codex-remote-plugin-install.json"
    ).write_text(
        json.dumps({"schema_version": 1, "remote_plugin_id": "demo"}),
        encoding="utf-8",
    )
    (profile / ".codex/.tmp/plugins/plugins").mkdir(parents=True)

    result = inventory(profile, workspace)

    items_by_path = {item["source_path"]: item for item in result["items"]}
    for expected_state, path in paths.items():
        assert items_by_path[str(path)]["catalog_state"] == expected_state
    versioned = items_by_path[str(paths["installed_third_party"])]
    assert versioned["name"] == "demo@1.2.3"
    assert versioned["installed_version"] == "1.2.3"
    assert versioned["manifest_version"] == "1.2.3"
    assert versioned["version_state"] == "matching_declared_versions"
    assert not any(
        item["source_path"].endswith(".codex-remote-plugin-install.json")
        for item in result["items"]
    )
    assert items_by_path[str(paths["unknown"])]["provenance_class"] == "unknown"
    assert result["catalog_summary"]["state_counts"]["catalog_cache"] == 1
    assert result["catalog_summary"]["root_count"] == len(result["locations"])
    assert result["limits"]["traversal_depth"] == plugin_context.MAX_TRAVERSAL_DEPTH


def test_bounded_directory_reader_does_not_materialize_the_whole_iterator(
    monkeypatch, tmp_path
):
    root = tmp_path / "many"
    root.mkdir()
    consumed = 0
    limit = 3

    def guarded_iterdir(_self):
        nonlocal consumed
        for index in range(1000):
            consumed += 1
            if consumed > limit + 1:
                raise AssertionError(
                    "directory traversal exceeded the bound plus truncation probe"
                )
            yield root / f"item-{index}"

    monkeypatch.setattr(Path, "iterdir", guarded_iterdir)
    children, truncated, state = plugin_context._bounded_children(root, limit)

    assert state == "read"
    assert truncated is True
    assert len(children) == limit
    assert consumed == limit + 1


def _metadata_fixture(tmp_path):
    profile = tmp_path / "profile"
    plugin = profile / ".gemini/config/plugins/demo"
    plugin.mkdir(parents=True)
    declarations = {
        "title": "Review catalogue",
        "name": "demo",
        "description": "Bounded source declarations",
        "repository": "https://example.invalid/demo",
        "license": "MIT",
        "modification_rights": "Requires review of the licence file",
        "target_clients": ["codex", "claude"],
        "trigger": "On explicit review request",
        "permissions": ["read_files"],
        "stop_conditions": "Stop on an unapproved scope",
        "dependencies": ["local-index"],
        "redistribution": "Source declaration only",
        "bundle": "Review tools",
        "env": {"TOKEN": "MANIFEST_SECRET_SENTINEL"},
        "instructions": "MANIFEST_BODY_SENTINEL",
    }
    (plugin / "plugin.json").write_text(json.dumps(declarations), encoding="utf-8")
    skill = profile / ".codex/skills/reviewer"
    skill.mkdir(parents=True)
    header = (
        "---\nname: reviewer\ndescription: >-\n"
        "  Review one selected file.\n  Stop at its scope boundary.\n"
        'supported_clients: ["codex"]\n'
        "license: MIT\npermissions: read_files\n---\n"
    )
    (skill / "SKILL.md").write_text(
        header + "SKILL_BODY_SENTINEL\n" * 10000, encoding="utf-8"
    )
    config = profile / ".codex/config.toml"
    config.write_text(
        '[mcp_servers.demo]\nenv = { TOKEN = "CONFIG_SECRET_SENTINEL" }\n',
        encoding="utf-8",
    )
    codex_plugin = profile / ".codex/plugins/cache/openai-curated-remote/demo/1.2.3"
    manifest = codex_plugin / ".codex-plugin/plugin.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        json.dumps({"name": "demo", "skills": "./skills/"}),
        encoding="utf-8",
    )
    skill_root = codex_plugin / "skills/reviewer"
    skill_root.mkdir(parents=True)
    (skill_root / "SKILL.md").write_text(
        "---\nname: reviewer\n---\nPACKAGE_SKILL_BODY_SENTINEL\n",
        encoding="utf-8",
    )
    claude_plugin = profile / ".claude/plugins/cache/marketplace/demo/1.2.3"
    claude_manifest = claude_plugin / ".claude-plugin/plugin.json"
    claude_manifest.parent.mkdir(parents=True)
    claude_manifest.write_text(
        json.dumps({"name": "demo", "skills": ["./skills/", "."]}),
        encoding="utf-8",
    )
    claude_skill = claude_plugin / "skills/reviewer"
    claude_skill.mkdir(parents=True)
    (claude_skill / "SKILL.md").write_text(
        "---\nname: reviewer\n---\nPACKAGE_CLAUDE_SKILL_BODY_SENTINEL\n",
        encoding="utf-8",
    )
    (claude_plugin / "SKILL.md").write_text(
        "---\nname: root-skill\n---\nPACKAGE_CLAUDE_ROOT_BODY_SENTINEL\n",
        encoding="utf-8",
    )
    return profile, plugin, skill, header


def test_catalogue_fields_are_evidenced_declarations_without_inferred_grants(tmp_path):
    profile, plugin, skill, header = _metadata_fixture(tmp_path)
    result = inventory(profile)
    by_path = {item["path"]: item for item in result["items"]}
    metadata = by_path[str(plugin)]["catalogue_metadata"]
    assert set(metadata["fields"]) == set(plugin_context.METADATA_POLICY["fields"])
    assert all(
        field["state"] == "declared_unverified" for field in metadata["fields"].values()
    )
    assert metadata["redistribution_decision"] == "not_reviewed_no_action"
    assert metadata["fields"]["title"]["evidence"] == {
        "path": str(plugin / "plugin.json"),
        "key": "title",
    }
    skill_metadata = by_path[str(skill)]["catalogue_metadata"]
    assert skill_metadata["source"]["byte_count"] == len(header.encode("utf-8"))
    assert skill_metadata["source"]["hash_basis"] == "skill_frontmatter"
    assert skill_metadata["fields"]["description"]["value"] == (
        "Review one selected file. Stop at its scope boundary."
    )
    assert skill_metadata["fields"]["modification_rights"]["state"] == "unknown"
    assert skill_metadata["fields"]["redistribution"]["state"] == "unknown"
    assert by_path[str(plugin)]["capability_states"] == {
        "installed": "installed_layout_observed",
        "discoverable": "not_tested",
        "callable": "not_tested",
        "body_loaded": "not_observed",
        "capability_body_returned": False,
    }
    codex_plugin = profile / ".codex/plugins/cache/openai-curated-remote/demo/1.2.3"
    declared = by_path[str(codex_plugin)]["declared_skill_entries"]
    assert declared["state"] == "declared_unverified"
    assert declared["source"]["key"] == "skills"
    assert declared["source"]["path"] == str(codex_plugin / ".codex-plugin/plugin.json")
    manifest_bytes = (codex_plugin / ".codex-plugin/plugin.json").read_bytes()
    expected_manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()
    assert declared["source"]["sha256"] == expected_manifest_sha256
    assert [entry["relative_path"] for entry in declared["entries"]] == [
        "skills/reviewer"
    ]
    assert all(entry["state"] == "declared_unverified" for entry in declared["entries"])
    assert all(
        entry["declaration"]["source_sha256"] == expected_manifest_sha256
        for entry in declared["entries"]
    )
    assert all(
        entry["skill_marker"]["state"] == "file_present_not_read"
        for entry in declared["entries"]
    )
    rendered = json.dumps(result)
    for sentinel in (
        "MANIFEST_SECRET_SENTINEL",
        "MANIFEST_BODY_SENTINEL",
        "SKILL_BODY_SENTINEL",
        "CONFIG_SECRET_SENTINEL",
        "PACKAGE_SKILL_BODY_SENTINEL",
        "PACKAGE_CLAUDE_SKILL_BODY_SENTINEL",
        "PACKAGE_CLAUDE_ROOT_BODY_SENTINEL",
    ):
        assert sentinel not in rendered

    claude_plugin = profile / ".claude/plugins/cache/marketplace/demo/1.2.3"
    claude_entries = by_path[str(claude_plugin)]["declared_skill_entries"]
    assert claude_entries["state"] == "declared_unverified"
    assert claude_entries["source"]["manifest_format"] == "claude_plugin_manifest"
    assert [entry["relative_path"] for entry in claude_entries["entries"]] == [
        "skills/reviewer",
        ".",
    ]


@pytest.mark.parametrize(
    ("declared_paths", "reason"),
    [
        (["../outside"], "unsafe_declared_path"),
        (["/tmp/outside"], "unsafe_declared_path"),
        (["./skills", "./skills"], "duplicate_declared_entry"),
    ],
)
def test_declared_package_skill_paths_refuse_escape_and_duplicates(
    tmp_path, declared_paths, reason
):
    profile = tmp_path / "profile"
    package = profile / ".codex/plugins/cache/openai-curated-remote/demo/1.2.3"
    manifest = package / ".codex-plugin/plugin.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"skills": declared_paths}), encoding="utf-8")
    skill = package / "skills/reviewer"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\n---\nBODY_SENTINEL", encoding="utf-8")

    item = next(
        item for item in inventory(profile)["items"] if item["path"] == str(package)
    )
    catalogue = item["declared_skill_entries"]
    assert catalogue["state"] == "unknown"
    assert catalogue["reason"] == reason
    assert catalogue["entries"] == []
    assert "BODY_SENTINEL" not in json.dumps(item)


def test_declared_package_skill_paths_skip_symlinked_entry_roots(tmp_path):
    profile = tmp_path / "profile"
    package = profile / ".codex/plugins/cache/openai-curated-remote/demo/1.2.3"
    manifest = package / ".codex-plugin/plugin.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"skills": "./skills"}), encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "SKILL.md").write_text("PRIVATE_BODY_SENTINEL", encoding="utf-8")
    (package / "skills").symlink_to(outside, target_is_directory=True)

    item = next(
        item for item in inventory(profile)["items"] if item["path"] == str(package)
    )
    catalogue = item["declared_skill_entries"]
    assert catalogue["state"] == "unknown"
    assert catalogue["reason"] == "declared_directory_unavailable_or_unsafe"
    assert catalogue["entries"] == []
    assert "PRIVATE_BODY_SENTINEL" not in json.dumps(item)


def test_declared_package_skill_paths_report_skipped_symlinked_entries(tmp_path):
    profile = tmp_path / "profile"
    package = profile / ".codex/plugins/cache/openai-curated-remote/demo/1.2.3"
    manifest = package / ".codex-plugin/plugin.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"skills": "./skills"}), encoding="utf-8")
    skills = package / "skills"
    skills.mkdir()
    safe_skill = skills / "safe"
    safe_skill.mkdir()
    (safe_skill / "SKILL.md").write_text(
        "---\n---\nSAFE_BODY_SENTINEL", encoding="utf-8"
    )
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "SKILL.md").write_text("PRIVATE_BODY_SENTINEL", encoding="utf-8")
    (skills / "linked").symlink_to(outside, target_is_directory=True)

    item = next(
        item for item in inventory(profile)["items"] if item["path"] == str(package)
    )
    catalogue = item["declared_skill_entries"]
    assert catalogue["state"] == "declared_unverified"
    assert catalogue["scan_state"] == "unsafe_entries_skipped"
    assert [entry["relative_path"] for entry in catalogue["entries"]] == ["skills/safe"]
    rendered = json.dumps(item)
    assert "SAFE_BODY_SENTINEL" not in rendered
    assert "PRIVATE_BODY_SENTINEL" not in rendered


def test_declared_package_skill_marker_symlink_is_refused(tmp_path):
    profile = tmp_path / "profile"
    package = profile / ".codex/plugins/cache/openai-curated-remote/demo/1.2.3"
    manifest = package / ".codex-plugin/plugin.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"skills": "./skill"}), encoding="utf-8")
    skill = package / "skill"
    skill.mkdir()
    external_marker = tmp_path / "SKILL.md"
    external_marker.write_text("PRIVATE_BODY_SENTINEL", encoding="utf-8")
    (skill / "SKILL.md").symlink_to(external_marker)

    item = next(
        item for item in inventory(profile)["items"] if item["path"] == str(package)
    )
    catalogue = item["declared_skill_entries"]
    assert catalogue["state"] == "unknown"
    assert catalogue["reason"] == "declared_skill_marker_unavailable_or_unsafe"
    assert catalogue["entries"] == []
    assert "PRIVATE_BODY_SENTINEL" not in json.dumps(item)


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("name: body without frontmatter", "frontmatter_not_found"),
        ("---\nname: one\nname: two\n---\n", "frontmatter_unreadable_or_invalid"),
        ("---\nname: unterminated", "frontmatter_unterminated"),
        ("---\n" + "x" * 8192, "frontmatter_exceeds_limit"),
        ("---\n---\n", "read"),
        ("---\nname: exact\n---", "read"),
    ],
)
def test_skill_frontmatter_refuses_invalid_or_unbounded_headers(
    tmp_path, header, expected
):
    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "SKILL.md").write_text(header, encoding="utf-8")
    metadata = plugin_context._skill_metadata(skill)
    assert metadata["source_state"] == expected
    assert "redistribution_decision" in metadata


def test_skill_frontmatter_and_manifest_links_are_not_followed(tmp_path):
    profile = tmp_path / "profile"
    external = tmp_path / "private.md"
    external.write_text("---\nname: PRIVATE_SENTINEL\n---\n", encoding="utf-8")
    skill = profile / ".codex/skills/linked"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").symlink_to(external)
    plugin = profile / ".gemini/config/plugins/linked"
    plugin.mkdir(parents=True)
    (plugin / "plugin.json").symlink_to(external)
    result = inventory(profile)
    assert "PRIVATE_SENTINEL" not in json.dumps(result)
    item = next(item for item in result["items"] if item["path"] == str(skill))
    assert item["catalogue_metadata"]["source_state"] == "frontmatter_symlink_skipped"


def test_catalogue_field_limits_use_utf8_bytes_and_never_truncate_rights(tmp_path):
    policy = plugin_context.METADATA_POLICY
    values = {
        "license": "😀" * (policy["value_utf8_bytes"] // 4),
        "modification_rights": "😀" * (policy["value_utf8_bytes"] // 4 + 1),
        "dependencies": ["dep"] * (policy["list_items"] + 1),
        "permissions": {"TOKEN": "SECRET_SENTINEL"},
    }
    result = plugin_context._catalogue_metadata(
        values, tmp_path, b"{}", "plugin_manifest"
    )
    assert result["fields"]["license"]["state"] == "declared_unverified"
    for field in ("modification_rights", "dependencies"):
        assert result["fields"][field] == {
            "state": "unknown",
            "value": None,
            "reason": "value_exceeds_limit",
        }
    assert result["fields"]["permissions"]["reason"] == "unsupported_or_empty_value"
    assert "SECRET_SENTINEL" not in json.dumps(result)


def test_duplicate_manifest_license_is_refused(tmp_path):
    profile = tmp_path / "profile"
    plugin = profile / ".gemini/config/plugins/ambiguous"
    plugin.mkdir(parents=True)
    (plugin / "plugin.json").write_text(
        '{"name":"ambiguous","license":"MIT","license":"proprietary"}',
        encoding="utf-8",
    )
    item = inventory(profile)["items"][0]
    assert item["metadata_state"] == "unreadable_or_invalid"
    assert item["declared_skill_entries"]["state"] == "unknown"
    assert item["declared_skill_entries"]["reason"] == "unreadable_or_invalid"
    assert item["catalogue_metadata"]["fields"]["license"]["state"] == "unknown"
    assert "manifest_name" not in item
    assert (
        item["catalogue_metadata"]["redistribution_decision"]
        == "not_reviewed_no_action"
    )


def test_powershell_catalogue_metadata_matches_python_inventory(tmp_path):
    pwsh = shutil.which("pwsh")
    if pwsh is None:
        pytest.skip("PowerShell is unavailable")
    profile, plugin, _, _ = _metadata_fixture(tmp_path)
    for name, header in {
        "empty": "---\n---\n",
        "duplicate": "---\nname: one\nname: two\n---\n",
        "large": "---\n" + "x" * 8192,
        "unterminated": "---\nname: unterminated",
        "eof": "---\nname: exact\n---",
        "literal": "---\nname: literal\ndescription: |-\n  line one\n  line two\n---\n",
    }.items():
        path = profile / ".codex/skills" / name
        path.mkdir()
        (path / "SKILL.md").write_text(header, encoding="utf-8")
    manifests = {
        "unicode-bounds": json.dumps(
            {
                "license": "😀" * 256,
                "modification_rights": "😀" * 257,
                "dependencies": ["dep"] * 17,
                "permissions": {"TOKEN": "SECRET_SENTINEL"},
            },
            ensure_ascii=False,
        ),
        "duplicate-license": '{"license":"MIT","license":"proprietary"}',
        "duplicate-escaped": '{"license":"MIT","\\u006cicense":"proprietary"}',
        "duplicate-nested": '{"env":{"TOKEN":"one","TOKEN":"two"}}',
        "separate-objects": '{"a":{"name":"one"},"b":{"name":"two"}}',
        "too-large": '{"description":"' + "x" * 65536 + '"}',
    }
    for name, manifest in manifests.items():
        path = plugin.parent / name
        path.mkdir()
        (path / "plugin.json").write_text(manifest, encoding="utf-8")
    root = plugin_context.CONTRACT_PATH.parent
    runner = tmp_path / "inventory.ps1"
    runner.write_text(
        r"""
param([string]$repoRoot, [string]$profileRoot)
$ErrorActionPreference = "Stop"
$source = [IO.File]::ReadAllText((Join-Path $repoRoot "server.ps1"))
$start = $source.IndexOf('$AnisGuardPluginContextContractPath =')
$end = $source.IndexOf('function Resolve-AnisGuardJourneyRepository', $start)
$block = $source.Substring($start, $end - $start).Replace('$PSScriptRoot', '$repoRoot')
Invoke-Expression $block
$mapping = Get-AnisGuardPluginContextAdapterMap
$locations = New-Object Collections.ArrayList
$items = New-Object Collections.ArrayList
foreach ($adapter in $mapping.adapters) {
    foreach ($location in $adapter.locations) {
        $arguments = @($locations, $items, $adapter, $location, $profileRoot, "user")
        [void](Add-AnisGuardPluginContextLocation @arguments)
    }
}
ConvertTo-Json -InputObject @($items) -Depth 20 -Compress
""",
        encoding="utf-8",
    )
    completed = subprocess.run(
        [pwsh, "-NoProfile", "-File", str(runner), str(root), str(profile)],
        check=True,
        text=True,
        capture_output=True,
        timeout=90,
    )
    windows = json.loads(completed.stdout)
    python = inventory(profile)["items"]

    # The existing PS adapter emits redundant separators when run on Linux.
    # Normalize only paths, preserving every metadata value and source hash.
    def normalized(value):
        if isinstance(value, dict):
            return {
                key: (
                    str(Path(entry))
                    if key in {"path", "source_path"}
                    else normalized(entry)
                )
                for key, entry in value.items()
            }
        if isinstance(value, list):
            return [normalized(entry) for entry in value]
        return value

    windows_by_path = {str(Path(item["path"])): item for item in windows}
    assert len(windows) == len(python)
    for item in python:
        counterpart = windows_by_path[item["path"]]
        assert (
            normalized(counterpart["catalogue_metadata"]) == item["catalogue_metadata"]
        )
        assert normalized(counterpart.get("declared_skill_entries")) == item.get(
            "declared_skill_entries"
        )
        assert counterpart["capability_states"] == item["capability_states"]


def test_powershell_plugin_context_normalizes_windows_relative_paths(tmp_path):
    pwsh = shutil.which("pwsh")
    if pwsh is None:
        pytest.skip("PowerShell is not installed")

    repo_root = plugin_context.CONTRACT_PATH.parent
    runner = tmp_path / "normalize_paths.ps1"
    runner.write_text(
        r"""
param([string]$repoRoot)
$ErrorActionPreference = "Stop"
$source = [IO.File]::ReadAllText((Join-Path $repoRoot "server.ps1"))
$start = $source.IndexOf('$AnisGuardPluginContextContractPath =')
$end = $source.IndexOf('function Resolve-AnisGuardJourneyRepository', $start)
$block = $source.Substring($start, $end - $start).Replace('$PSScriptRoot', '$repoRoot')
Invoke-Expression $block
ConvertTo-Json -InputObject @(
    (ConvertTo-AnisGuardPluginContextSlashPath '.codex-plugin\plugin.json'),
    (ConvertTo-AnisGuardPluginContextSlashPath 'skills\reviewer')
) -Compress
""",
        encoding="utf-8",
    )
    completed = subprocess.run(
        [pwsh, "-NoProfile", "-File", str(runner), str(repo_root)],
        check=True,
        text=True,
        capture_output=True,
        timeout=90,
    )
    assert json.loads(completed.stdout) == [
        ".codex-plugin/plugin.json",
        "skills/reviewer",
    ]
