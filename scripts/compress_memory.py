"""Deterministic episodic rotation, using the existing file recovery transaction."""

import argparse
import json
import re
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

MEMORY_FILES = (
    ".agents/memory/archival_memory.md",
    ".agents/memory/episodic_memory.md",
)


def episode_limit(value):
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value) and int(value) > 0:
        return int(value)
    raise ValueError("Episode limit must be a positive integer.")


def rotated_bytes(episodic, archival, max_episodes):
    """Preserve the exact preamble and whole episode blocks, including newlines."""
    limit = episode_limit(max_episodes)
    if episodic is None and archival is None:
        return episodic, archival
    if episodic is None or archival is None:
        raise ValueError("Both episodic and archival files are required for rotation.")
    text = episodic.decode("utf-8")
    archive = archival.decode("utf-8")
    offsets = [m.start() for m in re.finditer(r"(?m)^### Episode[ \t]", text)]
    count = len(offsets)
    rotate = max(0, count - limit)
    if not rotate and len(episodic) > 50 * 1024:
        rotate = min(max(1, count // 2), max(0, count - 1))
    if not rotate:
        return episodic, archival
    split = offsets[rotate]
    moved = text[offsets[0] : split]
    kept = text[: offsets[0]] + text[split:]
    newline = "\r\n" if "\r\n" in text else "\n"
    archive += (
        newline + "## Archived Episodes (Reviewed Rotation)" + newline * 2 + moved
    )
    return kept.encode("utf-8"), archive.encode("utf-8")


def stage_rotation(repo, max_episodes):
    """Transform only an isolated renderer mirror, never an owner repository."""
    from anisguard.platform import deployment_transaction as transaction

    archive_path, episode_path = (Path(repo) / p for p in MEMORY_FILES)
    _, episodic = transaction.snapshot(episode_path)
    _, archival = transaction.snapshot(archive_path)
    after_ep, after_arc = rotated_bytes(episodic, archival, max_episodes)
    for path, before, after in (
        (archive_path, archival, after_arc),
        (episode_path, episodic, after_ep),
    ):
        if after != before:
            transaction.atomic(path, after)


def rotation_sources(runtime):
    from anisguard.platform import deployment_transaction as transaction

    return {
        name: transaction.digest((runtime / name).read_bytes())
        for name in (
            "scripts/compress_memory.py",
            "anisguard/platform/deployment_transaction.py",
        )
    }


def rotation_plan(max_episodes, project_path):
    from anisguard.platform import deployment_transaction as transaction

    repo = transaction.safe(project_path)
    if not repo.is_dir():
        raise ValueError("Rotation repository must exist.")
    paths = [repo / p for p in MEMORY_FILES]
    states = [transaction.snapshot(p) for p in paths]
    archival, episodic = (item[1] for item in states)
    after_ep, after_arc = rotated_bytes(episodic, archival, max_episodes)
    entries = []
    for path, (before, content), after in zip(paths, states, (after_arc, after_ep)):
        entries.append(
            {
                "path": str(path),
                "scope": "project",
                "before": before,
                "before_bytes": content,
                "after_bytes": after,
                "after": {"sha256": transaction.digest(after), "mode": before["mode"]},
            }
        )
    runtime = Path(__file__).resolve().parents[1]
    plan = {
        "schema_version": 1,
        "root": str(repo),
        "repos": [str(repo)],
        "runtime": str(runtime),
        "sources": rotation_sources(runtime),
        "config": {"cb-rotate": True, "slider-episodes": episode_limit(max_episodes)},
        "files": entries,
    }
    identity = {
        **plan,
        "files": [
            {k: v for k, v in e.items() if not k.endswith("_bytes")} for e in entries
        ],
    }
    plan["preview_id"] = transaction.digest(transaction.encoded(identity))
    return plan


def compress_memory(max_episodes, project_path, expected_id=None, preview=False):
    from anisguard.platform import deployment_transaction as transaction

    plan = rotation_plan(max_episodes, project_path)
    if preview:
        result = transaction.public_preview(plan)
        result["followups"].update(
            indexing="Not run by standalone memory rotation",
            scheduler="Not changed by standalone memory rotation",
        )
        return result
    if not any(e["before"] != e["after"] for e in plan["files"]):
        if expected_id and expected_id != plan["preview_id"]:
            raise ValueError("Rotation changed after preview; review again.")
        return {"success": True, "changed": False, "receipt_dir": None}
    receipt = transaction.apply(
        plan,
        expected_id or plan["preview_id"],
        operation="memory_rotation",
        source_reader=rotation_sources,
    )
    cold_pack = None
    try:
        import cold_archive

        cold_pack = cold_archive.auto_pack_archival_if_needed(project_path)
    except Exception as exc:
        sys.stderr.write(f"[compress_memory] cold archive auto-pack skipped: {exc}\n")
        cold_pack = None
    return {
        "success": True,
        "changed": True,
        "receipt_dir": receipt,
        "cold_archive": cold_pack,
    }


def main():
    from anisguard.platform import deployment_transaction as transaction

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("max_episodes")
    parser.add_argument("project_path")
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--expected-preview")
    parser.add_argument("--reverse-receipt")
    args = parser.parse_args()
    try:
        if args.reverse_receipt:
            result = transaction.reverse(
                args.project_path,
                args.reverse_receipt,
                args.expected_preview,
                operation="memory_rotation",
                project_files=MEMORY_FILES,
                global_files=(),
            )
        else:
            result = compress_memory(
                args.max_episodes,
                args.project_path,
                args.expected_preview,
                args.preview,
            )
        print(json.dumps(result))
        return 0
    except (OSError, ValueError) as exc:
        print(f"Error compressing memory: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
