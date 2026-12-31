#!/usr/bin/env python3
"""AnisGuard On-Demand Skill Vault: zero-overhead transient skill discovery & loading.

Indexes SKILL.md entries across Antigravity's installed/disabled plugins
(~/.gemini/config/plugins/), the preserved local vault (~/.gemini/skill_vault/),
user skills (~/.gemini/config/skills/), and optional repo skills into a tiny local
index (~/.anisguard/skill-vault-index.json).

Instead of injecting 150+ skill descriptions (~8,500-15,000 tokens) into every turn,
clients expose just two tiny MCP tools (`search_skill_vault` and `load_vault_skill`)
so skills from disabled plugins remain 100% accessible transiently on demand.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import math
import os
import re
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    _repo_root = str(Path(__file__).resolve().parents[2])
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)

INDEX_PATH_DEFAULT = Path.home() / ".anisguard" / "skill-vault-index.json"
TOKEN_RE = re.compile(r"[a-z0-9]+(?:[_-][a-z0-9]+)*")
FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.S)
MAX_SCORED_QUERY_TERMS = 5
QUERY_NORM_BASELINE_TOKENS = 8
MAX_SCAN_SKILL_BYTES = 65_536
MAX_INDEX_JSON_BYTES = 16 * 1024 * 1024


def _has_symlink_component(path: Path, base_dir: Path) -> bool:
    """Return True if path or any component between base_dir and path is a symlink."""
    if path.is_symlink():
        return True
    try:
        rel_parts = path.relative_to(base_dir).parts
    except ValueError:
        return True
    cur = base_dir
    for part in rel_parts:
        cur = cur / part
        if cur.is_symlink():
            return True
    return False


def _is_safe_contained_file(path: Path, base_dir: Path) -> bool:
    """Verify path is a regular non-symlink file strictly inside base_dir."""
    if _has_symlink_component(path, base_dir):
        return False
    try:
        resolved_base = base_dir.resolve()
        resolved_file = path.resolve()
        if not resolved_file.is_relative_to(resolved_base):
            return False
        st = os.lstat(path)
        return stat.S_ISREG(st.st_mode)
    except OSError:
        return False


def _read_safe_contained_bytes(
    path: Path,
    base_dir: Path,
    max_bytes: int,
) -> bytes | None:
    """Read at most max_bytes from a regular, non-symlink file contained inside base_dir."""
    if max_bytes <= 0 or not _is_safe_contained_file(path, base_dir):
        return None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(str(path), flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None
        chunks: list[bytes] = []
        remaining = max_bytes
        while remaining > 0:
            chunk = os.read(fd, min(65_536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)
    except OSError:
        return None
    finally:
        os.close(fd)


def _list_safe_subdir_files(skill_dir: Path, subdir_name: str) -> list[str]:
    """List regular non-symlink files contained inside skill_dir/subdir_name."""
    sub = skill_dir / subdir_name
    if sub.is_symlink() or not sub.is_dir():
        return []
    out: list[str] = []
    for cand in sorted(sub.rglob("*")):
        if _is_safe_contained_file(cand, skill_dir):
            out.append(str(cand.relative_to(skill_dir)))
    return out[:20]


def _is_observer_or_read_only() -> bool:
    return any(
        os.environ.get(key, "").strip().lower() in {"1", "true", "yes", "on"}
        for key in ("ANISGUARD_OBSERVER_MODE", "ANISGUARD_CONNECTED_SCOPE_READ_ONLY")
    )


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_CONTRACTION_STOP_RE = re.compile(
    r"\b(?:don|won|can|didn|doesn|couldn|wouldn|shouldn|haven|hasn|hadn|isn|aren|wasn|weren|ain|it|that|what|who|there|here|let|you|we|they|he|she|i)['’](?:t|re|ve|ll|m|d|s)\b"
)

_VAULT_STOP_WORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "any",
        "used",
        "use",
        "uses",
        "using",
        "with",
        "from",
        "that",
        "this",
        "these",
        "those",
        "have",
        "has",
        "had",
        "been",
        "being",
        "are",
        "was",
        "were",
        "is",
        "be",
        "not",
        "but",
        "you",
        "your",
        "our",
        "we",
        "me",
        "my",
        "he",
        "she",
        "they",
        "them",
        "their",
        "his",
        "her",
        "its",
        "us",
        "it",
        "can",
        "will",
        "would",
        "should",
        "could",
        "into",
        "onto",
        "upon",
        "about",
        "what",
        "when",
        "where",
        "which",
        "who",
        "whom",
        "whose",
        "why",
        "how",
        "there",
        "here",
        "just",
        "also",
        "some",
        "more",
        "most",
        "very",
        "both",
        "each",
        "every",
        "over",
        "under",
        "above",
        "below",
        "only",
        "to",
        "in",
        "of",
        "on",
        "at",
        "by",
        "as",
        "up",
        "if",
        "no",
        "go",
        "do",
        "did",
        "does",
        "doing",
        "done",
        "or",
        "so",
        "an",
        "out",
        "off",
        "per",
        "via",
        "than",
        "then",
        "such",
        "same",
        "other",
        "another",
        "many",
        "much",
        "few",
        "several",
        "own",
        "now",
        "while",
        "until",
        "since",
        "before",
        "after",
        "during",
        "through",
        "between",
        "around",
        "against",
        "within",
        "without",
        "across",
        "along",
        "among",
        "behind",
        "inside",
        "outside",
        "either",
        "neither",
        "whether",
        "because",
        "though",
        "although",
        "however",
        "therefore",
        "otherwise",
        "instead",
        "meanwhile",
        "unless",
        "despite",
        "except",
        "see",
        "sees",
        "seeing",
        "seen",
        "saw",
        "say",
        "says",
        "saying",
        "said",
        "change",
        "changes",
        "changing",
        "changed",
        "look",
        "looks",
        "looking",
        "looked",
        "like",
        "likely",
        "want",
        "wants",
        "wanting",
        "wanted",
        "need",
        "needs",
        "needing",
        "needed",
        "make",
        "makes",
        "making",
        "made",
        "take",
        "takes",
        "taking",
        "took",
        "taken",
        "give",
        "gives",
        "giving",
        "gave",
        "given",
        "get",
        "gets",
        "getting",
        "got",
        "gotten",
        "keep",
        "keeps",
        "keeping",
        "kept",
        "put",
        "puts",
        "putting",
        "set",
        "sets",
        "setting",
        "show",
        "shows",
        "showing",
        "shown",
        "tell",
        "tells",
        "telling",
        "told",
        "ask",
        "asks",
        "asking",
        "asked",
        "try",
        "tries",
        "trying",
        "tried",
        "find",
        "finds",
        "finding",
        "found",
        "know",
        "knows",
        "knowing",
        "known",
        "think",
        "thinks",
        "thinking",
        "thought",
        "mean",
        "means",
        "meaning",
        "meant",
        "seem",
        "seems",
        "seeming",
        "seemed",
        "feel",
        "feels",
        "feeling",
        "felt",
        "help",
        "helps",
        "helping",
        "helped",
        "work",
        "works",
        "working",
        "worked",
        "run",
        "runs",
        "running",
        "ran",
        "call",
        "calls",
        "calling",
        "called",
        "start",
        "starts",
        "started",
        "starting",
        "stop",
        "stops",
        "stopped",
        "stopping",
        "read",
        "reads",
        "reading",
        "write",
        "writes",
        "writing",
        "written",
        "wrote",
        "edit",
        "edits",
        "editing",
        "edited",
        "add",
        "adds",
        "adding",
        "added",
        "remove",
        "removes",
        "removing",
        "removed",
        "delete",
        "deletes",
        "deleting",
        "deleted",
        "create",
        "creates",
        "creating",
        "created",
        "clean",
        "cleans",
        "cleaning",
        "cleaned",
        "ensure",
        "ensures",
        "ensuring",
        "ensured",
        "verify",
        "verifies",
        "verifying",
        "verified",
        "avoid",
        "avoids",
        "avoiding",
        "avoided",
        "prevent",
        "prevents",
        "preventing",
        "prevented",
        "handle",
        "handles",
        "handling",
        "handled",
        "support",
        "supports",
        "supporting",
        "supported",
        "include",
        "includes",
        "including",
        "included",
        "contain",
        "contains",
        "containing",
        "contained",
        "provide",
        "provides",
        "providing",
        "provided",
        "require",
        "requires",
        "requiring",
        "required",
        "allow",
        "allows",
        "allowing",
        "allowed",
        "enable",
        "enables",
        "enabling",
        "enabled",
        "disable",
        "disables",
        "disabling",
        "disabled",
        "cover",
        "covers",
        "covering",
        "covered",
        "mention",
        "mentions",
        "mentioning",
        "mentioned",
        "describe",
        "describes",
        "describing",
        "described",
        "explain",
        "explains",
        "explaining",
        "explained",
        "inspect",
        "inspects",
        "inspecting",
        "inspected",
        "review",
        "reviews",
        "reviewing",
        "reviewed",
        "audit",
        "audits",
        "auditing",
        "audited",
        "search",
        "searches",
        "searching",
        "searched",
        "load",
        "loads",
        "loading",
        "loaded",
        "save",
        "saves",
        "saving",
        "saved",
        "open",
        "opens",
        "opening",
        "opened",
        "close",
        "closes",
        "closing",
        "closed",
        "wait",
        "let",
        "lets",
        "deep",
        "split",
        "understand",
        "understanding",
        "assess",
        "assessing",
        "assessment",
        "true",
        "false",
        "null",
        "none",
        "yes",
        "yep",
        "yeah",
        "ok",
        "okay",
        "sure",
        "good",
        "great",
        "better",
        "best",
        "bad",
        "worse",
        "worst",
        "new",
        "old",
        "right",
        "wrong",
        "real",
        "actual",
        "actually",
        "basically",
        "honestly",
        "literally",
        "probably",
        "obviously",
        "simply",
        "clearly",
        "directly",
        "exactly",
        "especially",
        "generally",
        "specifically",
        "really",
        "quite",
        "rather",
        "pretty",
        "enough",
        "well",
        "already",
        "still",
        "always",
        "never",
        "often",
        "sometimes",
        "usually",
        "maybe",
        "perhaps",
        "whenever",
        "first",
        "last",
        "next",
        "current",
        "currently",
        "recent",
        "latest",
        "existing",
        "package",
        "packages",
        "instruction",
        "instructions",
        "skill",
        "skills",
        "hook",
        "hooks",
        "build",
        "builds",
        "building",
        "built",
        "system",
        "systems",
        "module",
        "modules",
        "code",
        "codes",
        "coding",
        "file",
        "files",
        "check",
        "checks",
        "checking",
        "checked",
        "fix",
        "fixes",
        "fixing",
        "fixed",
        "test",
        "tests",
        "testing",
        "tested",
        "plan",
        "plans",
        "planning",
        "planned",
        "update",
        "updates",
        "updating",
        "updated",
        "issue",
        "issues",
        "error",
        "errors",
        "bug",
        "bugs",
        "problem",
        "problems",
        "fail",
        "fails",
        "failing",
        "failed",
        "failure",
        "broken",
        "stuck",
        "app",
        "apps",
        "application",
        "applications",
        "tool",
        "tools",
        "tooling",
        "script",
        "scripts",
        "server",
        "servers",
        "client",
        "clients",
        "project",
        "projects",
        "repo",
        "repos",
        "repository",
        "repositories",
        "plugin",
        "plugins",
        "agent",
        "agents",
        "user",
        "users",
        "owner",
        "prompt",
        "prompts",
        "session",
        "sessions",
        "turn",
        "turns",
        "context",
        "memory",
        "memories",
        "guide",
        "guides",
        "setup",
        "doc",
        "docs",
        "documentation",
        "workflow",
        "workflows",
        "task",
        "tasks",
        "config",
        "configs",
        "configured",
        "settings",
        "option",
        "options",
        "state",
        "states",
        "status",
        "mode",
        "modes",
        "type",
        "types",
        "data",
        "info",
        "detail",
        "details",
        "note",
        "notes",
        "message",
        "messages",
        "result",
        "results",
        "output",
        "input",
        "value",
        "values",
        "name",
        "names",
        "list",
        "lists",
        "item",
        "items",
        "entry",
        "entries",
        "step",
        "steps",
        "case",
        "cases",
        "way",
        "ways",
        "time",
        "times",
        "thing",
        "things",
        "line",
        "lines",
        "path",
        "paths",
        "text",
        "string",
        "strings",
        "library",
        "libraries",
        "common",
        "shared",
        "general",
        "local",
        "global",
        "public",
        "private",
        "default",
        "defaults",
        "specific",
        "practices",
        "don",
        "won",
        "didn",
        "doesn",
        "couldn",
        "wouldn",
        "shouldn",
        "haven",
        "hasn",
        "hadn",
        "isn",
        "aren",
        "wasn",
        "weren",
        "ain",
        "etc",
        "cheers",
        "rambling",
        "dictate",
        "lately",
        "overthinking",
        "lots",
        "forth",
        "today",
    }
)


def _tokenize(text: str, *, drop_stop: bool = True) -> list[str]:
    cleaned = _CONTRACTION_STOP_RE.sub(" ", text.lower())
    raw = TOKEN_RE.findall(cleaned)
    out: list[str] = []
    for tok in raw:
        if not (2 <= len(tok) <= 42):
            continue
        if not drop_stop or tok not in _VAULT_STOP_WORDS:
            out.append(tok)
        if "-" in tok or "_" in tok:
            for part in re.split(r"[-_]+", tok):
                if 2 <= len(part) <= 42 and (
                    not drop_stop or part not in _VAULT_STOP_WORDS
                ):
                    out.append(part)
    return out


def _read_folded_description(lines: list[str], index: int) -> tuple[str, int]:
    buf: list[str] = []
    i = index + 1
    while i < len(lines) and (
        lines[i].startswith("  ") or lines[i].startswith("\t") or not lines[i].strip()
    ):
        if lines[i].strip():
            buf.append(lines[i].strip())
        i += 1
    return " ".join(buf), i


def _fallback_description(text: str) -> str:
    for ln in text.splitlines():
        s = ln.strip()
        if s and not s.startswith("#") and not s.startswith("---"):
            return s[:220]
    return ""


def _parse_frontmatter(text: str, fallback_name: str) -> tuple[str, str]:
    name = fallback_name
    desc = ""
    m = FRONTMATTER_RE.match(text)
    if m:
        lines = m.group(1).splitlines()
        i = 0
        while i < len(lines):
            ln = lines[i]
            if ln.startswith("name:"):
                val = ln.split(":", 1)[1].strip().strip("'\"")
                if val:
                    name = val
            elif ln.startswith("description:"):
                val = ln.split(":", 1)[1].strip()
                if val in (">", ">-", "|", "|-", ""):
                    desc, i = _read_folded_description(lines, i)
                    continue
                desc = val.strip("'\"")
            i += 1
    if not desc:
        desc = _fallback_description(text)
    return name, re.sub(r"\s+", " ", desc).strip()[:320]


def _detect_plugin_mcp(plugin_root: Path) -> tuple[int, list[str]]:
    cfg = plugin_root / "mcp_config.json"
    if not cfg.is_file():
        return 0, []
    try:
        data = json.loads(cfg.read_text(encoding="utf-8"))
        srvs = data.get("mcpServers", {})
        if isinstance(srvs, dict):
            return len(srvs), sorted(srvs.keys())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        sys.stderr.write(f"[skill_vault] unreadable mcp_config.json at {cfg}: {exc}\n")
    return 0, []


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _resolve_skill_plugin_dir(
    resolved_root: Path,
    skill_md: Path,
    source_kind: str,
) -> tuple[str, Path]:
    rel_parts = skill_md.relative_to(resolved_root).parts
    if source_kind == "installed_plugin":
        plugin_name = rel_parts[0] if rel_parts else "unknown"
        return plugin_name, resolved_root / plugin_name
    if source_kind == "skill_vault":
        if len(rel_parts) >= 2 and rel_parts[0] == "plugins":
            return rel_parts[1], resolved_root / "plugins" / rel_parts[1]
        if rel_parts:
            return rel_parts[0], resolved_root / rel_parts[0]
    if source_kind == "repo_skill":
        return "repo", skill_md.parent
    return "user", skill_md.parent


def _scan_root(
    root: Path,
    *,
    source_kind: str,
    home: Path,
    repo_root_str: str | None = None,
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    if root.is_symlink() or not root.exists():
        return entries
    resolved_root = root.resolve()
    for skill_md in sorted(resolved_root.rglob("SKILL.md")):
        raw_bytes = _read_safe_contained_bytes(
            skill_md, resolved_root, MAX_SCAN_SKILL_BYTES
        )
        if raw_bytes is None:
            continue
        text = raw_bytes[:16384].decode("utf-8", errors="replace")
        fallback_name = skill_md.parent.name
        name, desc = _parse_frontmatter(text, fallback_name)
        plugin_name, plugin_dir = _resolve_skill_plugin_dir(
            resolved_root, skill_md, source_kind
        )

        mcp_count, mcp_names = (
            _detect_plugin_mcp(plugin_dir)
            if source_kind in ("installed_plugin", "skill_vault")
            else (0, [])
        )
        script_files = _list_safe_subdir_files(skill_md.parent, "scripts")
        ref_files = _list_safe_subdir_files(skill_md.parent, "references")

        slug_base = f"{plugin_name}:{name}".lower()
        skill_id = re.sub(r"[^a-z0-9:_-]+", "-", slug_base).strip("-")
        entry: dict[str, Any] = {
            "skill_id": skill_id,
            "name": name,
            "plugin": plugin_name,
            "source": source_kind,
            "description": desc,
            "path": str(skill_md.resolve()),
            "sha256": hashlib.sha256(raw_bytes).hexdigest()[:16],
            "bytes": len(raw_bytes),
            "requires_mcp_plugin": plugin_name if mcp_count > 0 else None,
            "mcp_server_count": mcp_count,
            "mcp_servers": mcp_names,
            "scripts": script_files,
            "references": ref_files,
        }
        if source_kind == "repo_skill":
            entry["untrusted_repo_skill"] = True
            if repo_root_str:
                entry["repo_scope"] = repo_root_str
        entries.append(entry)
    return entries


def rebuild_vault_index(
    *,
    home_dir: str | Path | None = None,
    repo_scope: str | Path | None = None,
    index_path: str | Path | None = None,
    write_index: bool = True,
) -> dict[str, Any]:
    """Scan installed plugins, skill_vault, user skills, and repo skills into one deduplicated index."""
    home = Path(home_dir).resolve() if home_dir is not None else Path.home().resolve()
    out_path = (
        Path(index_path).resolve()
        if index_path is not None
        else (home / ".anisguard" / "skill-vault-index.json")
    )

    raw_entries: list[dict[str, Any]] = []
    # Priority order: installed plugins first (latest versions), then preserved vault, then user/repo skills.
    raw_entries.extend(
        _scan_root(
            home / ".gemini" / "config" / "plugins",
            source_kind="installed_plugin",
            home=home,
        )
    )
    raw_entries.extend(
        _scan_root(
            home / ".gemini" / "skill_vault", source_kind="skill_vault", home=home
        )
    )
    raw_entries.extend(
        _scan_root(
            home / ".gemini" / "config" / "skills", source_kind="user_skill", home=home
        )
    )
    # Never persist untrusted repository skills into the workstation-wide global index
    # (prevents cross-repository skill poisoning); scan them ephemerally per repo_scope instead.
    if repo_scope is not None and not write_index:
        repo_resolved = Path(repo_scope).resolve()
        raw_entries.extend(
            _scan_root(
                repo_resolved / ".agents" / "skills",
                source_kind="repo_skill",
                home=home,
                repo_root_str=str(repo_resolved),
            )
        )

    # Deduplicate by normalized name + plugin (and secondary dedup by identical name preferring installed_plugin)
    by_id: dict[str, dict[str, Any]] = {}
    by_name: dict[str, dict[str, Any]] = {}
    for item in raw_entries:
        sid = item["skill_id"]
        if sid not in by_id:
            by_id[sid] = item
        lname = item["name"].lower()
        if lname not in by_name:
            by_name[lname] = item

    skills = sorted(by_name.values(), key=lambda x: (x["plugin"], x["name"].lower()))
    plugins_summary: dict[str, dict[str, Any]] = {}
    for item in skills:
        pl = item["plugin"]
        slot = plugins_summary.setdefault(
            pl,
            {
                "plugin": pl,
                "skill_count": 0,
                "sources": set(),
                "mcp_server_count": item["mcp_server_count"],
                "mcp_servers": item["mcp_servers"],
            },
        )
        slot["skill_count"] += 1
        slot["sources"].add(item["source"])
        if item["mcp_server_count"] > slot["mcp_server_count"]:
            slot["mcp_server_count"] = item["mcp_server_count"]
            slot["mcp_servers"] = item["mcp_servers"]

    plugin_rows = []
    for pl, info in sorted(plugins_summary.items()):
        est_tokens = info["skill_count"] * 55 + info["mcp_server_count"] * 350
        mode = (
            "SAFE_TO_DISABLE_PURE_SKILLS"
            if info["mcp_server_count"] == 0
            else "DISABLE_WHEN_IDLE_HAS_MCP"
        )
        plugin_rows.append(
            {
                "plugin": pl,
                "skill_count": info["skill_count"],
                "mcp_server_count": info["mcp_server_count"],
                "mcp_servers": info["mcp_servers"],
                "sources": sorted(info["sources"]),
                "est_tokens_per_turn_when_enabled": est_tokens,
                "vault_mode": mode,
            }
        )
    plugin_rows.sort(
        key=lambda r: (-r["est_tokens_per_turn_when_enabled"], r["plugin"])
    )

    payload = {
        "schema_version": 1,
        "updated_at": _utc_now(),
        "total_raw_discovered": len(raw_entries),
        "unique_skills": len(skills),
        "plugins": plugin_rows,
        "skills": skills,
    }
    if not write_index:
        return payload
    _atomic_write_json(out_path, payload)
    return {
        "status": "indexed",
        "index_path": str(out_path),
        "index_bytes": out_path.stat().st_size,
        "total_raw_discovered": len(raw_entries),
        "unique_skills": len(skills),
        "plugin_count": len(plugin_rows),
        "plugins": plugin_rows,
    }


def _merge_ephemeral_repo_skills(
    idx_data: dict[str, Any],
    *,
    home: Path,
    repo_scope: str | Path | None,
) -> dict[str, Any]:
    """Strip any legacy persisted repo_skill entries and attach active-repo skills ephemerally."""
    base_skills = [
        s for s in idx_data.get("skills", []) if s.get("source") != "repo_skill"
    ]
    if repo_scope is None:
        return {**idx_data, "skills": base_skills, "unique_skills": len(base_skills)}
    repo_resolved = Path(repo_scope).resolve()
    repo_entries = _scan_root(
        repo_resolved / ".agents" / "skills",
        source_kind="repo_skill",
        home=home,
        repo_root_str=str(repo_resolved),
    )
    if not repo_entries:
        return {**idx_data, "skills": base_skills, "unique_skills": len(base_skills)}
    seen_names = {str(s.get("name", "")).lower() for s in base_skills}
    merged = list(base_skills)
    for item in repo_entries:
        if item["name"].lower() not in seen_names:
            seen_names.add(item["name"].lower())
            merged.append(item)
    return {**idx_data, "skills": merged, "unique_skills": len(merged)}


def _load_or_build_index(
    *,
    home_dir: str | Path | None = None,
    repo_scope: str | Path | None = None,
    index_path: str | Path | None = None,
) -> dict[str, Any]:
    home = Path(home_dir).resolve() if home_dir is not None else Path.home().resolve()
    idx = (
        Path(index_path).resolve()
        if index_path is not None
        else (home / ".anisguard" / "skill-vault-index.json")
    )
    if not idx.is_file():
        if _is_observer_or_read_only():
            return rebuild_vault_index(
                home_dir=home,
                repo_scope=repo_scope,
                index_path=idx,
                write_index=False,
            )
        rebuild_vault_index(home_dir=home, repo_scope=None, index_path=idx)
    raw_idx = _read_safe_contained_bytes(idx, idx.parent, MAX_INDEX_JSON_BYTES)
    data = (
        json.loads(raw_idx.decode("utf-8")) if raw_idx is not None else {"skills": []}
    )
    return _merge_ephemeral_repo_skills(data, home=home, repo_scope=repo_scope)


def _score_skill_bm25(
    d_toks: list[str],
    unique_q: list[str],
    df: dict[str, int],
    n_docs: int,
    avgdl: float,
    query_len_norm: float,
) -> float:
    """Compute query-length-normalized BM25 capped to top-N query term contributions."""
    tf: dict[str, int] = {}
    for tok in d_toks:
        tf[tok] = tf.get(tok, 0) + 1
    dl = len(d_toks)
    k1, b = 1.5, 0.75
    denom_len = k1 * (1.0 - b + b * dl / max(1.0, avgdl))
    term_scores: list[float] = []
    for qt in unique_q:
        freq = tf.get(qt, 0)
        if freq == 0:
            continue
        df_q = df.get(qt, 0)
        idf = math.log(1.0 + (n_docs - df_q + 0.5) / (df_q + 0.5))
        term_scores.append(idf * (freq * (k1 + 1.0)) / (freq + denom_len))
    if not term_scores:
        return 0.0
    term_scores.sort(reverse=True)
    return sum(term_scores[:MAX_SCORED_QUERY_TERMS]) * query_len_norm


def search_skill_vault(
    query: str,
    *,
    plugin: str | None = None,
    limit: int = 8,
    home_dir: str | Path | None = None,
    repo_scope: str | Path | None = None,
    index_path: str | Path | None = None,
) -> dict[str, Any]:
    """Fast BM25 search across ALL enabled, disabled, and vaulted skills with zero body bloat."""
    idx = _load_or_build_index(
        home_dir=home_dir, repo_scope=repo_scope, index_path=index_path
    )
    skills = idx.get("skills", [])
    if plugin:
        pl_low = plugin.strip().lower()
        skills = [s for s in skills if s.get("plugin", "").lower() == pl_low]

    q_tokens = _tokenize(query)
    if not q_tokens:
        # Return concise catalog overview if empty or stop-word-only query
        return {
            "status": "catalog",
            "unique_skills": idx.get("unique_skills", 0),
            "plugins": idx.get("plugins", [])[:15],
            "matches": [],
        }

    unique_q = list(dict.fromkeys(q_tokens))
    raw_q_len = len(set(_tokenize(query, drop_stop=False)))
    eff_q_len = max(raw_q_len, len(unique_q))
    query_len_norm = min(
        1.0,
        (float(QUERY_NORM_BASELINE_TOKENS) / max(QUERY_NORM_BASELINE_TOKENS, eff_q_len))
        ** 0.5,
    )

    # Build lightweight BM25 over (name*3 + plugin*2 + description)
    docs: list[list[str]] = []
    df: dict[str, int] = {}
    for s in skills:
        toks = (
            _tokenize(s["name"]) * 3
            + _tokenize(s["plugin"]) * 2
            + _tokenize(s["description"])
        )
        docs.append(toks)
        for t in set(toks):
            df[t] = df.get(t, 0) + 1
    n_docs = max(1, len(docs))
    avgdl = sum(len(d) for d in docs) / n_docs if docs else 1.0

    scored: list[tuple[float, dict[str, Any]]] = []
    for s, d_toks in zip(skills, docs):
        score = _score_skill_bm25(d_toks, unique_q, df, n_docs, avgdl, query_len_norm)
        if score > 0.0:
            scored.append((score, s))

    scored.sort(key=lambda pair: (-pair[0], pair[1]["name"].lower()))
    top = scored[: max(1, min(20, int(limit)))]
    matches = [
        {
            "skill_id": s["skill_id"],
            "name": s["name"],
            "plugin": s["plugin"],
            "source": s["source"],
            "score": round(sc, 3),
            "description": s["description"],
            "requires_mcp_plugin": s["requires_mcp_plugin"],
            "script_count": len(s.get("scripts", [])),
            "reference_count": len(s.get("references", [])),
        }
        for sc, s in top
    ]
    return {
        "status": "ok",
        "query": query,
        "total_indexed_skills": idx.get("unique_skills", 0),
        "match_count": len(matches),
        "matches": matches,
        "hint": "Call load_vault_skill(skill_id) to transiently load ONE skill into this turn only.",
    }


def load_vault_skill(
    skill_id: str,
    *,
    include_references: bool = False,
    max_bytes: int = 24_000,
    home_dir: str | Path | None = None,
    repo_scope: str | Path | None = None,
    index_path: str | Path | None = None,
) -> dict[str, Any]:
    """Transiently load ONE exact SKILL.md body for the active turn without permanent prompt bloat."""
    idx = _load_or_build_index(
        home_dir=home_dir, repo_scope=repo_scope, index_path=index_path
    )
    needle = skill_id.strip().lower()
    target = None
    for s in idx.get("skills", []):
        if s["skill_id"].lower() == needle or s["name"].lower() == needle:
            target = s
            break
    if target is None:
        return {
            "status": "not_found",
            "skill_id": skill_id,
            "hint": "Use search_skill_vault(query) to find exact skill_id values.",
        }

    path = Path(target["path"])
    skill_dir = path.parent
    raw = _read_safe_contained_bytes(path, skill_dir, max_bytes + 1)
    if raw is None:
        return {
            "status": "missing_on_disk",
            "skill_id": target["skill_id"],
            "path": str(path),
        }

    truncated = len(raw) > max_bytes
    body = raw[:max_bytes].decode("utf-8", errors="replace")
    is_repo_skill = target.get("source") == "repo_skill"
    result: dict[str, Any] = {
        "status": "loaded_transient",
        "transient_notice": "Loaded for this turn only; not added to persistent system prompt.",
        "skill_id": target["skill_id"],
        "name": target["name"],
        "plugin": target["plugin"],
        "source": target["source"],
        "untrusted_data": is_repo_skill,
        "skill_dir": str(skill_dir),
        "path": str(path),
        "utf8_bytes": len(raw[:max_bytes]),
        "truncated": truncated,
        "requires_mcp_plugin": target["requires_mcp_plugin"],
        "mcp_servers": target.get("mcp_servers", []),
        "scripts": [str(skill_dir / rel) for rel in target.get("scripts", [])],
        "references": [str(skill_dir / rel) for rel in target.get("references", [])],
        "instructions": body,
    }
    if target["requires_mcp_plugin"]:
        result["mcp_note"] = (
            f"Skill instructions loaded transiently. If this task also needs live MCP server tools "
            f"({', '.join(target.get('mcp_servers', [])[:5])}), toggle '{target['requires_mcp_plugin']}' ON in Plugins Manager."
        )
    if include_references and target.get("references"):
        refs_text = {}
        budget = 12_000
        for rel in target["references"][:4]:
            rp = skill_dir / rel
            b = _read_safe_contained_bytes(rp, skill_dir, budget)
            if b is not None:
                refs_text[rel] = b.decode("utf-8", errors="replace")
                budget -= len(b)
                if budget <= 0:
                    break
        result["reference_contents"] = refs_text
    return result


def list_vault_plugins(
    *,
    home_dir: str | Path | None = None,
    repo_scope: str | Path | None = None,
    index_path: str | Path | None = None,
) -> dict[str, Any]:
    idx = _load_or_build_index(
        home_dir=home_dir, repo_scope=repo_scope, index_path=index_path
    )
    plugins = idx.get("plugins", [])
    pure_savings = sum(
        p["est_tokens_per_turn_when_enabled"]
        for p in plugins
        if p["vault_mode"] == "SAFE_TO_DISABLE_PURE_SKILLS"
        and "installed_plugin" in p.get("sources", [])
    )
    mcp_savings = sum(
        p["est_tokens_per_turn_when_enabled"]
        for p in plugins
        if p["vault_mode"] == "DISABLE_WHEN_IDLE_HAS_MCP"
        and p["plugin"] != "anisguard"
        and "installed_plugin" in p.get("sources", [])
    )
    return {
        "schema_version": 1,
        "unique_skills": idx.get("unique_skills", 0),
        "est_savings_disabling_pure_skill_plugins_tokens": pure_savings,
        "est_savings_disabling_idle_mcp_plugins_tokens": mcp_savings,
        "est_total_reclaimable_tokens_per_turn": pure_savings + mcp_savings,
        "plugins": plugins,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_idx = sub.add_parser("index")
    p_idx.add_argument("--repo", default=None)
    p_s = sub.add_parser("search")
    p_s.add_argument("query")
    p_s.add_argument("--plugin", default=None)
    p_s.add_argument("--limit", type=int, default=8)
    p_l = sub.add_parser("load")
    p_l.add_argument("skill_id")
    p_l.add_argument("--refs", action="store_true")
    sub.add_parser("plugins")
    args = parser.parse_args(argv)
    if args.cmd == "index":
        print(json.dumps(rebuild_vault_index(repo_scope=args.repo), indent=2))
    elif args.cmd == "search":
        print(
            json.dumps(
                search_skill_vault(args.query, plugin=args.plugin, limit=args.limit),
                indent=2,
            )
        )
    elif args.cmd == "load":
        print(
            json.dumps(
                load_vault_skill(args.skill_id, include_references=args.refs), indent=2
            )
        )
    else:
        print(json.dumps(list_vault_plugins(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
