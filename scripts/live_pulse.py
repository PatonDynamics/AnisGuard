#!/usr/bin/env python3
"""1-command Live Truth Pulse CLI: immediately tells you whether AnisGuard is WORKING."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

SCRIPT_DIR = str(Path(__file__).resolve().parent)
ROOT = Path(__file__).resolve().parent.parent
sys.path = [p for p in sys.path if p != SCRIPT_DIR]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
else:
    sys.path.insert(0, str(ROOT))

from anisguard.core.live_pulse import (  # noqa: E402
    collect_live_pulse,
    collect_statusline,
    format_statusline,
)


def _color(text: str, code: str, use_color: bool) -> str:
    return f"\033[{code}m{text}\033[0m" if use_color else text


def render_cli(report: dict, *, use_color: bool = True) -> str:
    verdict = report.get("verdict", "OFF_OR_BROKEN")
    badge_color = {"WORKING": "1;32", "DEGRADED": "1;33", "OFF_OR_BROKEN": "1;31"}.get(
        verdict, "1;31"
    )
    badge = _color(
        f"[ {report.get('verdict_label', verdict)} ]", badge_color, use_color
    )
    lines = [
        "=" * 72,
        f"ANISGUARD LIVE TRUTH PULSE  {badge}",
        f"Repository: {report.get('repo_scope')}   Checked: {report.get('checked_at')}",
        f"Summary:    {report.get('headline')}",
        "-" * 72,
    ]
    status_style = {
        "ok": ("OK  ", "32"),
        "degraded": ("WARN", "33"),
        "error": ("FAIL", "31"),
    }
    for gate_name in ("engine", "hook", "runtime", "clients", "workspace"):
        gate = (report.get("gates") or {}).get(gate_name)
        if not gate:
            continue
        tag, color = status_style.get(gate.get("status", "error"), ("FAIL", "31"))
        lines.append(
            f"  {_color(tag, color, use_color)}  {gate_name.upper():<10} {gate.get('summary', '')}"
        )
        if gate.get("fix"):
            lines.append(f"        -> Fix: {gate['fix']}")
    if report.get("next_fix"):
        lines.append("-" * 72)
        lines.append(f"NEXT FIX: {report['next_fix']}")
    lines.append("=" * 72)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo", type=Path, default=ROOT, help="Repository scope to check"
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parser.add_argument(
        "--statusline",
        action="store_true",
        help="Emit zero-network single-line status (<5 ms) from local working telemetry",
    )
    parser.add_argument(
        "--watch",
        type=float,
        default=0.0,
        help="Refresh continuously every N seconds (Ctrl+C to stop)",
    )
    args = parser.parse_args(argv)
    if args.statusline:
        info = collect_statusline(args.repo)
        if args.json:
            print(json.dumps(info, sort_keys=True))
        else:
            print(format_statusline(info))
        return 0
    use_color = sys.stdout.isatty() and not args.json

    try:
        while True:
            report = collect_live_pulse(args.repo)
            if args.watch > 0 and sys.stdout.isatty() and not args.json:
                sys.stdout.write("\033[2J\033[H")
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                print(render_cli(report, use_color=use_color))
            if args.watch <= 0:
                verdict = report.get("verdict")
                if verdict == "WORKING":
                    return 0
                return 2 if verdict == "DEGRADED" else 1
            time.sleep(max(1.0, args.watch))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
