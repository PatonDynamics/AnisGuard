#!/usr/bin/env python3
"""Check release/runtime metadata against the canonical capability registry."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NATIVE_STEP2_MARKERS = (
    b"get_workflow_profile",
    b"checkpoint_interval",
    b"outer_envelope_allowance_bytes",
    b"max_response_bytes",
    b"forensic",
)
NATIVE_CURRENT_MARKERS = NATIVE_STEP2_MARKERS + (
    b"agent_launch_manifest",
    b"working_set",
    b"global_context",
    b"get_global_context",
    b"memory_lifecycle",
    b"client_capability",
)


def require(pattern: str, text: str, label: str) -> str:
    match = re.search(pattern, text)
    if not match:
        raise SystemExit(f"Release metadata check failed: missing {label}")
    return match.group(1)


def check_native_binaries(native_mcp: str, build_provenance: str) -> None:
    expected_markers = (
        native_mcp.encode(),
        build_provenance.encode(),
        b"health_schema",
        b"3_repository_plus_3_global",
    ) + NATIVE_CURRENT_MARKERS
    for binary_name in ("gem-core", "gem-core.exe"):
        binary_path = ROOT / binary_name
        if not binary_path.is_file():
            continue
        if not all(marker in binary_path.read_bytes() for marker in expected_markers):
            raise SystemExit(
                f"Release metadata check failed: {binary_name} differs from "
                "registry version/schema/workflow-evidence contract"
            )


def check_windows_ci_contract(native_mcp: str) -> None:
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    harness = (ROOT / "tests" / "windows" / "Test-AnisGuardWindows.ps1").read_text(
        encoding="utf-8"
    )
    guide = (ROOT / "docs" / "WINDOWS_INSTALL_GUIDE.md").read_text(encoding="utf-8")
    required_workflow_markers = (
        "actions/checkout@v7",
        "actions/setup-python@v7",
        "actions/setup-node@v7",
        "cl.exe",
        "--native-binary release-bundle/gem-core-ci.exe",
        "Test-AnisGuardWindows.ps1 -RequireNativeMcp",
    )
    missing_workflow = [
        marker for marker in required_workflow_markers if marker not in workflow
    ]
    if missing_workflow:
        raise SystemExit(
            "Release metadata check failed: Windows CI contract is missing: "
            + ", ".join(missing_workflow)
        )
    if "gem-core-1.10.0-ci.exe" in workflow:
        raise SystemExit(
            "Release metadata check failed: Windows CI still binds its filename "
            "to stale native version 1.10.0"
        )
    required_harness_markers = (
        'Join-Path $root "capability_ledger.json"',
        "$ledger.registry.mcp.native.version",
        "serverInfo.version -eq $expectedNativeVersion",
        "version = $expectedNativeVersion",
    )
    missing_harness = [
        marker for marker in required_harness_markers if marker not in harness
    ]
    if missing_harness:
        raise SystemExit(
            "Release metadata check failed: Windows native harness is not "
            "ledger-versioned: " + ", ".join(missing_harness)
        )
    if 'version -eq "1.10.0"' in harness or 'version = "1.10.0"' in harness:
        raise SystemExit(
            "Release metadata check failed: Windows native harness still accepts "
            "stale native version 1.10.0"
        )
    guide_marker = (
        "native version declared in the packaged capability ledger "
        f"(currently {native_mcp})"
    )
    if guide_marker not in guide:
        raise SystemExit(
            "Release metadata check failed: Windows guide does not identify the "
            "ledger-declared native version"
        )


def _check_contract_schemas(
    schemas: dict[str, object],
    registry: dict[str, object],
    python_source: str,
) -> None:
    plugin_contract = json.loads(
        (ROOT / "plugin_context_contract.json").read_text(encoding="utf-8")
    )
    if plugin_contract.get("schema") != schemas["plugin_context"]:
        raise SystemExit(
            "Release metadata check failed: plugin-context schema differs from registry"
        )
    client_contract = json.loads(
        (ROOT / "client_capability_contract.json").read_text(encoding="utf-8")
    )
    if client_contract.get("schema_version") != schemas["client_capability"]:
        raise SystemExit(
            "Release metadata check failed: client-capability schema differs "
            "from registry"
        )
    if (
        client_contract.get("anisguard_build", {}).get("build_provenance")
        != registry["build_provenance"]
    ):
        raise SystemExit(
            "Release metadata check failed: client-capability build provenance "
            "differs from registry"
        )
    context_source = (ROOT / "anisguard/platform/context_estimator.py").read_text(
        encoding="utf-8"
    )
    powershell_source = (ROOT / "server.ps1").read_text(encoding="utf-8")
    context_schema = schemas["context_estimate"]
    if f'"schema": {context_schema}' not in context_source:
        raise SystemExit(
            "Release metadata check failed: Python context schema differs from registry"
        )
    if not re.search(rf"schema\s*=\s*{context_schema}\b", powershell_source):
        raise SystemExit(
            "Release metadata check failed: PowerShell context schema "
            "differs from registry"
        )
    if "native/Python MCP protocol contract" in python_source:
        raise SystemExit(
            "Release metadata check failed: Python reference gateway is "
            "mislabelled as the native protocol contract"
        )


def main() -> int:
    ledger = json.loads((ROOT / "capability_ledger.json").read_text(encoding="utf-8"))
    registry = ledger["registry"]
    product_registry = registry["product"]
    mcp_registry = registry["mcp"]
    schemas = registry["schemas"]

    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    product_version = package["version"]
    if product_version != product_registry["version"]:
        raise SystemExit(
            "Release metadata check failed: package version differs from registry: "
            f"package={product_version}, registry={product_registry['version']}"
        )
    html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    if "<h1>ANISGUARD</h1>" not in html:
        raise SystemExit(
            "Release metadata check failed: missing UI brand header (<h1>ANISGUARD</h1>)"
        )
    build_version = require(
        r"BUILD ([0-9]+\.[0-9]+\.[0-9]+) // SCOPED MEMORY MCP",
        html,
        "UI build version",
    )
    if build_version != product_version:
        raise SystemExit(
            "Release metadata check failed: package/UI versions differ: "
            f"package={product_version}, build={build_version}"
        )

    python_source = (ROOT / "mcp_server.py").read_text(encoding="utf-8")
    python_contract = (ROOT / "anisguard_contract.py").read_text(encoding="utf-8")
    cpp_contract = (ROOT / "anisguard_contract.hpp").read_text(encoding="utf-8")
    native_source = (ROOT / "gem-core.cpp").read_text(encoding="utf-8")
    python_mcp = mcp_registry["python_reference"]["version"]
    native_mcp = mcp_registry["native"]["version"]
    generated_checks = {
        "Python reference MCP version": (
            f'PYTHON_REFERENCE_VERSION = "{python_mcp}"' in python_contract
        ),
        "native MCP version": f'kNativeVersion[] = "{native_mcp}"' in cpp_contract,
        "MCP protocol": (
            f'kMcpProtocol[] = "{mcp_registry["protocol"]}"' in cpp_contract
        ),
        "native generated-contract include": (
            '#include "anisguard_contract.hpp"' in native_source
        ),
        "Python generated-contract import": (
            "from anisguard_contract import (" in python_source
        ),
        "native memory health schema": (
            f"kMemoryHealthSchema = {schemas['memory_health']}" in cpp_contract
        ),
        "capability ledger schema": (
            f"kCapabilityLedgerSchema = {schemas['capability_ledger']}" in cpp_contract
        ),
    }
    missing = [label for label, present in generated_checks.items() if not present]
    if missing:
        raise SystemExit(
            "Release metadata check failed: generated registry wiring missing: "
            + ", ".join(missing)
        )

    _check_contract_schemas(schemas, registry, python_source)
    check_native_binaries(native_mcp, registry["build_provenance"])
    check_windows_ci_contract(native_mcp)

    print(
        f"Release metadata passed: product={product_version}, "
        f"native MCP={native_mcp}, Python reference MCP={python_mcp}, "
        f"health schema={schemas['memory_health']}, "
        f"capability schema={schemas['capability_ledger']}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
