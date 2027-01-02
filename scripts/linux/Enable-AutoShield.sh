#!/bin/bash
# Owned schedules require an original expiring review and explicit acknowledgement.
set -eu
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
if [ "$(basename "$SCRIPT_DIR")" = "linux" ] && [ "$(basename "$(dirname "$SCRIPT_DIR")")" = "scripts" ] && [ -f "$SCRIPT_DIR/../../server.py" ]; then
  SCRIPT_DIR="$(cd -- "$SCRIPT_DIR/../.." && pwd -P)"
fi
read -r -d '' PYTHON_SOURCE <<'PY_DRIVER' || true
import argparse
import hashlib
import json
import os
import re
import sys
from datetime import timedelta
from pathlib import Path

RUNTIME = Path(sys.argv.pop(1)).resolve(strict=True)
sys.path.insert(0, str(RUNTIME))
from anisguard.platform import scheduler_transaction as scheduler  # noqa: E402 -- fixed runtime import

REVIEW_OWNER = "anisguard-cli-review-v1"
REVIEW_DIR = ".anisguard/scheduler-reviews-v1"
MAX_REVIEWS = 128
MAX_JSON = 256 * 1024
FIELDS = {
    "generated_by",
    "schema_version",
    "kind",
    "runtime",
    "root",
    "user_root",
    "user_identity",
    "repos",
    "files",
    "scheduler_plan",
    "source_receipt",
    "source_receipt_hash",
    "sources",
    "created_at",
    "valid_until",
    "preview_id",
    "payload_hash",
}


def encoded(value):
    try:
        data = (
            json.dumps(
                value,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            )
            + "\n"
        ).encode("utf-8")
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError("Invalid bounded review JSON") from exc
    if len(data) > MAX_JSON:
        raise ValueError("Review JSON exceeds its byte bound")
    return data


def sources():
    from anisguard.paths import resolve_runtime_script

    return {
        name: hashlib.sha256(
            scheduler._read(
                resolve_runtime_script(RUNTIME, name), scheduler.MAX_SOURCE_BYTES
            )
        ).hexdigest()
        for name in (
            "Enable-AutoShield.sh",
            "Remove-Shield.sh",
            "anisguard/platform/scheduler_transaction.py",
            "anisguard/platform/deployment_transaction.py",
            "working_set.py",
        )
    }


def identity(record):
    return scheduler._digest(
        {
            key: record[key]
            for key in (
                "kind",
                "runtime",
                "root",
                "user_root",
                "user_identity",
                "repos",
                "files",
                "sources",
                "source_receipt",
                "source_receipt_hash",
            )
        }
        | {
            "scheduler_preview_id": None
            if record["scheduler_plan"] is None
            else record["scheduler_plan"]["preview_id"]
        }
    )


def record_for(kind, root, home, repos, plan=None, receipt=None):
    now = scheduler._now()
    created = plan["created_at"] if plan is not None else scheduler._stamp(now)
    until = (
        plan["valid_until"]
        if plan is not None
        else scheduler._stamp(now + timedelta(seconds=600))
    )
    value = {
        "generated_by": REVIEW_OWNER,
        "schema_version": 1,
        "kind": kind,
        "runtime": str(RUNTIME),
        "root": str(root),
        "user_root": str(home),
        "user_identity": scheduler._identity(),
        "repos": [str(p) for p in repos],
        "files": [],
        "scheduler_plan": plan,
        "source_receipt": None if receipt is None else str(receipt),
        "source_receipt_hash": None
        if receipt is None
        else hashlib.sha256(scheduler._read(receipt / "receipt.json")).hexdigest(),
        "sources": sources(),
        "created_at": created,
        "valid_until": until,
    }
    value["preview_id"] = identity(value)
    value["payload_hash"] = scheduler._digest(value)
    encoded(value)
    return value


def validate_record(value, expected, home, target=None):
    if (
        not isinstance(value, dict)
        or set(value) != FIELDS
        or value["generated_by"] != REVIEW_OWNER
        or type(value["schema_version"]) is not int
        or value["schema_version"] != 1
        or value["kind"] not in ("scheduler", "scheduler_reverse")
    ):
        raise ValueError("Unknown helper review schema")
    if (
        value["runtime"] != str(RUNTIME)
        or value["user_root"] != str(home)
        or value["user_identity"] != scheduler._identity()
        or (target is not None and value["root"] != str(target))
    ):
        raise ValueError("Review scope differs from this caller")
    root = scheduler._path(value["root"], directory=True)
    if (
        value["files"] != []
        or not isinstance(value["repos"], list)
        or not 1 <= len(value["repos"]) <= 32
        or any(
            not scheduler._path(p, directory=True).is_relative_to(root)
            for p in value["repos"]
        )
    ):
        raise ValueError("Invalid scheduler review repository scope")
    if (
        value["preview_id"] != identity(value)
        or value["payload_hash"]
        != scheduler._digest({k: v for k, v in value.items() if k != "payload_hash"})
        or expected != value["preview_id"]
    ):
        raise ValueError("Exact original helper review acknowledgement required")
    now = scheduler._now()
    created = scheduler._time(value["created_at"])
    until = scheduler._time(value["valid_until"])
    if until - created != timedelta(seconds=600) or now < created or now >= until:
        raise ValueError("Original helper review expired; issue a new preview")
    if sources() != value["sources"]:
        raise ValueError("Helper source changed after review")
    if value["kind"] == "scheduler":
        plan = value["scheduler_plan"]
        if (
            not isinstance(plan, dict)
            or any(
                plan.get(k) != value[k]
                for k in ("root", "user_root", "user_identity", "runtime", "repos")
            )
            or plan.get("created_at") != value["created_at"]
            or plan.get("valid_until") != value["valid_until"]
        ):
            raise ValueError("Original scheduler plan scope or issuance drifted")
        if (
            value["source_receipt"] is not None
            or value["source_receipt_hash"] is not None
        ):
            raise ValueError("Unexpected scheduler restoration source")
    else:
        review = value["scheduler_plan"]
        if (
            not isinstance(review, dict)
            or review.get("root") != value["root"]
            or review.get("user_root") != value["user_root"]
            or review.get("receipt_dir") != value["source_receipt"]
            or not isinstance(review.get("preview_id"), str)
        ):
            raise ValueError(
                "Original scheduler restoration review is missing or foreign"
            )
        receipt = scheduler._path(value["source_receipt"], directory=True)
        if (
            hashlib.sha256(scheduler._read(receipt / "receipt.json")).hexdigest()
            != value["source_receipt_hash"]
        ):
            raise ValueError("Scheduler restoration receipt changed after review")
    return root


def review_path(value, home):
    path = scheduler._path(value)
    base = scheduler._path(home / REVIEW_DIR)
    if path.parent != base or not re.fullmatch("[a-f0-9]{32}\\.json", path.name):
        raise ValueError("Private review requires scheduler-reviews-v1 and a32hex.json")
    return path, base


def store_review(path, value, home):
    path, base = review_path(path, home)
    if base.exists() and (
        not base.is_dir()
        or base.stat().st_uid != os.getuid()
        or base.stat().st_mode & 0o077
    ):
        raise ValueError("Private review directory ownership or permissions unverified")
    if base.exists() and len(list(base.iterdir())) >= MAX_REVIEWS:
        raise ValueError("Review capacity reached; historical records preserved")
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    raw = encoded(value)
    prefix = ("{" + '"generated_by":"' + REVIEW_OWNER + '",\n').encode()
    body = dict(value)
    body.pop("generated_by")
    raw = prefix + encoded(body)[1:]
    scheduler._create(path, raw)
    return str(path)


def load_review(path, home):
    path, base = review_path(path, home)
    info = path.stat(follow_symlinks=False)
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Private review file permissions unverified")
    raw = scheduler._read(path, MAX_JSON)
    if not raw.startswith(('{"generated_by":"' + REVIEW_OWNER + '",\n').encode()):
        raise ValueError("Unknown private review collision preserved")
    return scheduler._parse(raw)


def saved_choices(home, enable):
    if not enable:
        return {}
    directory = scheduler._path(
        os.environ.get("ANISGUARD_STATE_DIR", str(home / ".anisguard"))
    )
    path = scheduler._path(directory / "config.json")
    if not path.exists():
        return {}
    raw = scheduler._read(path)
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    value = scheduler._parse(raw)
    if not isinstance(value, dict):
        raise ValueError("Saved choices must be an object")
    return value


def emit(value):
    sys.stdout.buffer.write(b"[SCHEDULER_RESULT] " + encoded(value))
    sys.stdout.buffer.flush()


def main():
    parser = argparse.ArgumentParser(
        description="Apply hourly settings only after an exact original review."
    )
    parser.add_argument("-t", "--target")
    parser.add_argument("-d", "--disable", action="store_true")
    parser.add_argument("--inspect", action="store_true")
    parser.add_argument("--plan-file")
    parser.add_argument("--apply", dest="expected")
    parser.add_argument("--reverse", dest="receipt")
    parser.add_argument(
        "--mechanism", choices=("auto", "systemd", "cron"), default="auto"
    )
    parser.add_argument("--user-root", default=str(Path.home()))
    args = parser.parse_args()
    home = scheduler._path(args.user_root, directory=True)
    target = (
        None if args.target is None else scheduler._path(args.target, directory=True)
    )
    if args.inspect:
        if args.expected or args.plan_file or args.receipt:
            raise ValueError("Inspect cannot also apply or retain a review")
        emit(
            {
                **scheduler.inspect(home),
                "outcome": "inspect",
                "scheduler_applied": False,
                "preview": False,
            }
        )
        return
    if args.expected:
        if not args.plan_file:
            raise ValueError(
                "Apply requires the original private --plan-file from preview"
            )
        record = load_review(args.plan_file, home)
        root = validate_record(record, args.expected, home, target)
        if args.receipt is not None and record["source_receipt"] != str(
            scheduler._path(args.receipt, directory=True)
        ):
            raise ValueError("Restoration receipt differs from original review")
        if record["kind"] == "scheduler":
            plan = record["scheduler_plan"]
            current = saved_choices(home, plan["enable"])
            result = scheduler.apply(plan, plan["preview_id"], current_config=current)
        else:
            result = scheduler.reverse(
                root,
                record["source_receipt"],
                record["scheduler_plan"]["preview_id"],
                home,
            )
        emit(
            {
                **result,
                "outcome": "applied" if record["kind"] == "scheduler" else "reversed",
                "preview": False,
                "review_id": record["preview_id"],
            }
        )
        return
    root = target or home
    if args.receipt:
        public = scheduler.reverse(root, args.receipt, user_root=home)
        record = record_for(
            "scheduler_reverse", root, home, [root], receipt=Path(args.receipt)
        )
        record["scheduler_plan"] = public
        record["preview_id"] = identity(record)
        record["payload_hash"] = scheduler._digest(
            {k: v for k, v in record.items() if k != "payload_hash"}
        )
    else:
        enable = not args.disable
        plan = scheduler.prepare(
            root,
            [root],
            saved_choices(home, enable),
            RUNTIME,
            home,
            enable=enable,
            mechanism=args.mechanism,
        )
        public = scheduler.public_preview(plan)
        if not enable and plan["before"]["ownership"]["sha256"] is None:
            emit(
                {
                    "success": True,
                    "outcome": "unchanged",
                    "state": "unchanged",
                    "no_change": True,
                    "preview": True,
                    "scheduler_applied": False,
                    "registered": False,
                    "enabled": False,
                    "running": False,
                    "root": str(root),
                    "user_root": str(home),
                    "before_hash": plan["before_hash"],
                    "source_only": True,
                    "real_os_acceptance": False,
                    "side_effects": "none",
                }
            )
            return
        record = record_for("scheduler", root, home, [root], plan)
    retained = (
        None if args.plan_file is None else store_review(args.plan_file, record, home)
    )
    emit(
        {
            "success": True,
            "outcome": "preview",
            "preview": True,
            "scheduler_applied": False,
            "preview_id": record["preview_id"],
            "valid_until": record["valid_until"],
            "plan_file": retained,
            "plan_retained": retained is not None,
            "side_effects": "none"
            if retained is None
            else "private_review_record_written",
            "scheduler": public,
            "policy": (
                "original_review_required; saved_choices_store_only; "
                "files_and_schedules_restore_separately"
            ),
        }
    )


try:
    main()
except (ValueError, OSError, TypeError, KeyError, AttributeError) as exc:
    outcome = getattr(exc, "outcome", {})
    emit(
        {
            "success": False,
            "outcome": "refused_or_failed",
            "preview": False,
            "scheduler_applied": False,
            "reason": str(exc),
            **outcome,
        }
    )
    raise SystemExit(1) from None
PY_DRIVER
exec python3 -c "$PYTHON_SOURCE" "$SCRIPT_DIR" "$@"
