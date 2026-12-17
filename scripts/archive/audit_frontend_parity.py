#!/usr/bin/env python3
"""
Audit Frontend-to-Backend Parity
Checks all API endpoints called from ui/ against server.py (Linux) and server.ps1 (Windows).
"""

import os
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
UI_DIR = REPO_ROOT / "ui"
SERVER_PY = REPO_ROOT / "server.py"
SERVER_PS1 = REPO_ROOT / "server.ps1"


def extract_ui_endpoints():
    ui_endpoints = {}
    pattern = re.compile(r"['\"`](/api/[a-zA-Z0-9_\-\/]+)['\"`]")
    for root, _, files in os.walk(UI_DIR):
        for f in files:
            if f.endswith(".js") or f.endswith(".html"):
                p = Path(root) / f
                rel = p.relative_to(REPO_ROOT)
                try:
                    txt = p.read_text(encoding="utf-8", errors="ignore")
                except OSError as exc:
                    sys.stderr.write(
                        f"[audit_frontend_parity] skipped unreadable {rel}: {exc}\n"
                    )
                    continue
                matches = pattern.findall(txt)
                for ep in matches:
                    ui_endpoints.setdefault(ep, set()).add(str(rel))
    return ui_endpoints


def extract_server_py_routes():
    if not SERVER_PY.exists():
        return set()
    txt = SERVER_PY.read_text(encoding="utf-8", errors="ignore")
    # match patterns like self.path == "/api/..." or self.path.startswith("/api/...") or r"/api/..."
    py_routes = set(re.findall(r"['\"](/api/[a-zA-Z0-9_\-\/]+)['\"]", txt))
    return py_routes


def extract_server_ps1_routes():
    if not SERVER_PS1.exists():
        return set()
    txt = SERVER_PS1.read_text(encoding="utf-8", errors="ignore")
    # match patterns like $url.AbsolutePath -eq "/api/..." or -like "/api/..."
    ps1_routes = set(re.findall(r"['\"](/api/[a-zA-Z0-9_\-\/]+)['\"]", txt))
    return ps1_routes


def main():
    ui_eps = extract_ui_endpoints()
    py_routes = extract_server_py_routes()
    ps1_routes = extract_server_ps1_routes()

    print("=" * 80)
    print("ANISGUARD FRONTEND-TO-BACKEND PARITY AUDIT")
    print(f"UI Endpoints found: {len(ui_eps)}")
    print(f"server.py routes found: {len(py_routes)}")
    print(f"server.ps1 routes found: {len(ps1_routes)}")
    print("=" * 80)

    missing_in_py = []
    missing_in_ps1 = []
    parity_ok = []

    for ep, callers in sorted(ui_eps.items()):
        # Check if route is directly in py_routes or matched as prefix
        in_py = ep in py_routes or any(
            ep.startswith(r) or r.startswith(ep) for r in py_routes
        )
        in_ps1 = ep in ps1_routes or any(
            ep.startswith(r) or r.startswith(ep) for r in ps1_routes
        )

        caller_str = ", ".join(sorted(callers))

        if not in_py:
            missing_in_py.append((ep, caller_str))
        if not in_ps1:
            missing_in_ps1.append((ep, caller_str))
        if in_py and in_ps1:
            parity_ok.append((ep, caller_str))

    print("\n[1] FULL PARITY (UI -> Python server.py & PowerShell server.ps1):")
    for ep, callers in parity_ok:
        print(f"  ✓ {ep:<35} [Used in: {callers}]")

    print("\n[2] MISSING IN PYTHON SERVER (server.py) - CRITICAL UI DEFECTS:")
    if not missing_in_py:
        print("  None! All UI endpoints are handled in server.py.")
    else:
        for ep, callers in missing_in_py:
            print(f"  ✗ {ep:<35} [Used in: {callers}]")

    print("\n[3] MISSING IN WINDOWS POWERSHELL SERVER (server.ps1) - PARITY GAPS:")
    if not missing_in_ps1:
        print("  None! All UI endpoints are handled in server.ps1.")
    else:
        for ep, callers in missing_in_ps1:
            print(f"  ! {ep:<35} [Used in: {callers}]")

    print("\n" + "=" * 80)


if __name__ == "__main__":
    main()
