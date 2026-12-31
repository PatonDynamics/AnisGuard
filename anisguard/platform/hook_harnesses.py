"""Declarative multi-harness hook registry for AnisGuard.

Single source of truth describing how supported coding-agent harnesses locate,
structure, invoke, and consume AnisGuard startup and capture hooks. Keeps
host-specific schemas, runtime-path updates, output formatting, and diagnostic
detection centralized instead of drifting across scripts.
"""

from __future__ import annotations

import copy
import re
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_RELEASE_PATH_RE = re.compile(
    r"((?:[A-Za-z]:)?[^\"'\s]+[/\\]runtime[/\\]releases[/\\]anisguard-v[0-9A-Za-z._-]+[/\\])(scripts[/\\]hook_capture\.py)"
)

HARNESS_ALIASES: dict[str, str] = {
    "antigravity": "antigravity",
    "codex": "codex",
    "claude": "claude_code",
    "claude-code": "claude_code",
    "claude_code": "claude_code",
    "cursor": "cursor",
    "windsurf": "windsurf",
    "cline": "cline",
    "roo": "roo_code",
    "roo-code": "roo_code",
    "roo_code": "roo_code",
    "opencode": "opencode",
    "gemini": "gemini_cli",
    "gemini-cli": "gemini_cli",
    "gemini_cli": "gemini_cli",
}
_CAPTURE_ONLY_FALLBACK_HOSTS: tuple[str, ...] = ("generic", "vscode")

CLAUDE_INDEX = "anisguard-claude-index.bin"
# A capture script that handles Claude Code's checkpoint requests and compaction
# notes contains this name. Older scripts accept the host but do neither.
CLAUDE_CAPTURE = "claude-checkpoints-v1"
_CLAUDE_SUFFIX = " || exit 1"
# The hook group that `antigravity_hooks` manages by name.
OWNER_CONTROL_HOOK = "anisguard-owner-control-v1"
# The arguments AnisGuard writes after the Python program, and whether options may
# follow: activity capture, a sealed startup hook, a source-tree startup hook, and
# the Antigravity checkpoint guard.
_HOOK_COMMANDS: tuple[tuple[str, tuple[str, ...], bool], ...] = (
    (
        "hook_capture.py",
        ("<script>", "--event", "<event>", "--host", "<host>", "--repo", "<repo>"),
        False,
    ),
    (
        "ordinary_chat_context.py",
        ("-I", "-S", "-B", "-c", "<launcher>", "<script>", "<script hash>")
        + ("<verifier>", "<verifier hash>", "<host>", "<repo>", "<runtime>"),
        True,
    ),
    (
        "ordinary_chat_context.py",
        ("-B", "<script>", "<host>", "--repo", "<repo>", "--runtime", "<runtime>"),
        True,
    ),
    (
        "antigravity_workflow_guard_v2.py",
        ("<script>", "-Event", "<event>", "-Repo", "<repo>"),
        True,
    ),
)
_ENGINE_FILES = ("gem-core", "gem-core.exe", "gem-core.cpp")


@dataclass(frozen=True)
class HarnessSpec:
    """Declarative specification for one coding-agent hook harness."""

    harness_id: str
    display_name: str
    workspace_config_relpath: str
    user_config_relpath: str
    config_format: str
    hook_schema_style: str
    startup_events: tuple[str, ...]
    capture_events: tuple[str, ...]
    output_channel: str
    supports_pre_invocation_dedup: bool
    supports_post_compaction_reset: bool
    supports_reviewed_launcher: bool
    maturity: str = "declared"
    default_timeout_seconds: int = 20
    capture_timeout_seconds: int = 5
    tool_matcher: str = (
        "read_file|view_file|write_file|edit_file|write_to_file|"
        "replace_file_content|multi_replace_file_content|run_command"
    )


HOOK_HARNESSES: dict[str, HarnessSpec] = {
    "antigravity": HarnessSpec(
        harness_id="antigravity",
        display_name="Antigravity",
        workspace_config_relpath=".agents/hooks.json",
        user_config_relpath=".gemini/antigravity/hooks.json",
        config_format="json",
        hook_schema_style="antigravity_grouped",
        startup_events=("SessionStart", "PreInvocation"),
        capture_events=("PostToolUse", "PostInvocation"),
        output_channel="injectSteps",
        supports_pre_invocation_dedup=True,
        supports_post_compaction_reset=True,
        supports_reviewed_launcher=True,
        maturity="verified",
    ),
    "codex": HarnessSpec(
        harness_id="codex",
        display_name="Codex CLI",
        workspace_config_relpath=".codex/hooks.json",
        user_config_relpath=".codex/hooks.json",
        config_format="json",
        hook_schema_style="nested_hooks_object",
        startup_events=("UserPromptSubmit",),
        capture_events=("PostToolUse", "PreCompact", "Stop"),
        output_channel="hookSpecificOutput",
        supports_pre_invocation_dedup=False,
        supports_post_compaction_reset=True,
        supports_reviewed_launcher=True,
        maturity="verified",
    ),
    "claude_code": HarnessSpec(
        harness_id="claude_code",
        display_name="Claude Code",
        # Commands hold this computer's paths, so they belong in the local file.
        workspace_config_relpath=".claude/settings.local.json",
        user_config_relpath=".claude/settings.json",
        config_format="json",
        hook_schema_style="nested_hooks_object",
        startup_events=("UserPromptSubmit", "SessionStart"),
        capture_events=("PostToolUse", "PreCompact", "Stop"),
        output_channel="hookSpecificOutput",
        supports_pre_invocation_dedup=False,
        supports_post_compaction_reset=True,
        supports_reviewed_launcher=True,
        maturity="experimental",
        tool_matcher="Read|Edit|Write|MultiEdit|NotebookEdit|Bash",
    ),
    "cursor": HarnessSpec(
        harness_id="cursor",
        display_name="Cursor",
        workspace_config_relpath=".cursor/hooks.json",
        user_config_relpath=".cursor/hooks.json",
        config_format="json",
        hook_schema_style="cursor_flat_events",
        startup_events=("beforeSubmitPrompt",),
        capture_events=("afterFileEdit", "stop"),
        output_channel="additionalContext",
        supports_pre_invocation_dedup=False,
        supports_post_compaction_reset=True,
        supports_reviewed_launcher=False,
        maturity="declared",
    ),
    "windsurf": HarnessSpec(
        harness_id="windsurf",
        display_name="Windsurf",
        workspace_config_relpath=".windsurf/hooks.json",
        user_config_relpath=".codeium/windsurf/hooks.json",
        config_format="json",
        hook_schema_style="cursor_flat_events",
        startup_events=("pre_user_prompt",),
        capture_events=("post_write_code", "post_run_command"),
        output_channel="additionalContext",
        supports_pre_invocation_dedup=False,
        supports_post_compaction_reset=True,
        supports_reviewed_launcher=False,
        maturity="declared",
    ),
    "cline": HarnessSpec(
        harness_id="cline",
        display_name="Cline",
        workspace_config_relpath=".clinerules/hooks/anisguard-hooks.json",
        user_config_relpath=".cline/hooks/anisguard-hooks.json",
        config_format="json",
        hook_schema_style="script_manifest",
        startup_events=("UserPromptSubmit",),
        capture_events=("PostToolUse", "TaskCancel"),
        output_channel="contextModification",
        supports_pre_invocation_dedup=False,
        supports_post_compaction_reset=True,
        supports_reviewed_launcher=False,
        maturity="declared",
    ),
    "roo_code": HarnessSpec(
        harness_id="roo_code",
        display_name="Roo Code",
        workspace_config_relpath=".roo/hooks.json",
        user_config_relpath=".roo/hooks.json",
        config_format="json",
        hook_schema_style="nested_hooks_object",
        startup_events=("UserPromptSubmit",),
        capture_events=("PostToolUse", "Stop"),
        output_channel="additionalContext",
        supports_pre_invocation_dedup=False,
        supports_post_compaction_reset=True,
        supports_reviewed_launcher=False,
        maturity="legacy_archived",
    ),
    "opencode": HarnessSpec(
        harness_id="opencode",
        display_name="OpenCode",
        workspace_config_relpath=".opencode/anisguard-hooks.json",
        user_config_relpath=".config/opencode/anisguard-hooks.json",
        config_format="json",
        hook_schema_style="script_manifest",
        startup_events=("session.created",),
        capture_events=("tool.execute.after", "session.idle"),
        output_channel="additionalContext",
        supports_pre_invocation_dedup=False,
        supports_post_compaction_reset=True,
        supports_reviewed_launcher=False,
        maturity="declared",
    ),
    "gemini_cli": HarnessSpec(
        harness_id="gemini_cli",
        display_name="Gemini CLI",
        workspace_config_relpath=".gemini/settings.json",
        user_config_relpath=".gemini/settings.json",
        config_format="json",
        hook_schema_style="nested_hooks_object",
        startup_events=("BeforeAgent",),
        capture_events=("AfterTool", "PreCompress", "SessionEnd"),
        output_channel="hookSpecificOutput",
        supports_pre_invocation_dedup=False,
        supports_post_compaction_reset=True,
        supports_reviewed_launcher=False,
        maturity="experimental",
    ),
}

SUPPORTED_CAPTURE_HOSTS: tuple[str, ...] = tuple(
    sorted(
        set(HOOK_HARNESSES.keys())
        | set(HARNESS_ALIASES.keys())
        | set(_CAPTURE_ONLY_FALLBACK_HOSTS)
    )
)


def resolve_harness_id(host: str | None) -> str:
    """Resolve user/CLI host aliases to a canonical harness identifier."""
    norm = str(host or "").strip().lower()
    return HARNESS_ALIASES.get(norm, norm or "generic")


def get_harness_spec(harness_id: str) -> HarnessSpec:
    """Return the HarnessSpec for a registered harness or raise ValueError."""
    canonical = resolve_harness_id(harness_id)
    if canonical not in HOOK_HARNESSES:
        raise ValueError(f"Unsupported hook harness: {harness_id}")
    return HOOK_HARNESSES[canonical]


def list_harnesses() -> list[dict[str, Any]]:
    """Return serializable metadata for all registered hook harnesses."""
    return [
        {
            "harness_id": spec.harness_id,
            "display_name": spec.display_name,
            "workspace_config_relpath": spec.workspace_config_relpath,
            "user_config_relpath": spec.user_config_relpath,
            "hook_schema_style": spec.hook_schema_style,
            "startup_events": list(spec.startup_events),
            "capture_events": list(spec.capture_events),
            "output_channel": spec.output_channel,
            "supports_pre_invocation_dedup": spec.supports_pre_invocation_dedup,
            "supports_post_compaction_reset": spec.supports_post_compaction_reset,
            "supports_reviewed_launcher": spec.supports_reviewed_launcher,
            "maturity": spec.maturity,
        }
        for spec in HOOK_HARNESSES.values()
    ]


def format_startup_output(
    host: str,
    message: str,
    *,
    use_system_message: bool = False,
    is_unavailable: bool = False,
) -> dict[str, Any]:
    """Format a startup context message according to the harness output channel."""
    canonical = resolve_harness_id(host)
    spec = HOOK_HARNESSES.get(canonical)
    channel = spec.output_channel if spec is not None else "systemMessage"
    if channel == "injectSteps":
        if use_system_message:
            return {"injectSteps": [{"systemMessage": {"systemMessage": message}}]}
        return {"injectSteps": [{"ephemeralMessage": message}]}
    if channel == "hookSpecificOutput":
        if canonical == "codex" and is_unavailable:
            return {"systemMessage": message}
        event_name = (
            spec.startup_events[0]
            if spec is not None and spec.startup_events
            else "UserPromptSubmit"
        )
        body = {
            "hookEventName": event_name,
            "additionalContext": message,
        }
        if canonical == "codex":
            return {"hookSpecificOutput": body}
        return {"continue": True, "hookSpecificOutput": body}
    if channel == "contextModification":
        return {"cancel": False, "contextModification": message}
    if channel == "additionalContext":
        return {"continue": True, "additionalContext": message}
    return {"systemMessage": message}


def format_capture_output(
    host: str,
    event_name: str,
    *,
    note: str | None = None,
) -> dict[str, Any]:
    """Format a non-blocking capture/PreCompact hook response for a harness."""
    canonical = resolve_harness_id(host)
    spec = HOOK_HARNESSES.get(canonical)
    channel = spec.output_channel if spec is not None else "empty"
    if note:
        if canonical == "codex":
            return {"continue": True, "systemMessage": note}
        if channel == "injectSteps":
            return {"injectSteps": [{"ephemeralMessage": note}]}
        if channel == "hookSpecificOutput":
            return {
                "continue": True,
                "hookSpecificOutput": {
                    "hookEventName": event_name,
                    "additionalContext": note,
                },
            }
        if channel == "contextModification":
            return {"cancel": False, "contextModification": note}
        if channel == "additionalContext":
            return {"continue": True, "additionalContext": note}
        return {"continue": True, "systemMessage": note}
    if canonical in {"codex", "claude_code", "gemini_cli", "roo_code"}:
        return {"continue": True, "suppressOutput": True}
    if canonical == "cline":
        return {"cancel": False}
    return {}


def build_capture_command(
    runtime: str | Path,
    repo: str | Path,
    harness_id: str,
    event_name: str,
    *,
    python_exe: str = "python3",
) -> str:
    """Build a shell-safe capture hook command targeting the sealed runtime."""
    canonical = resolve_harness_id(harness_id)
    script = Path(runtime) / "scripts" / "hook_capture.py"
    return shlex.join(
        [
            python_exe,
            str(script),
            "--event",
            event_name,
            "--host",
            canonical,
            "--repo",
            str(Path(repo)),
        ]
    )


def _canonical_capture_event(harness_event: str) -> str:
    mapping = {
        "PostToolUse": "PostToolUse",
        "AfterTool": "PostToolUse",
        "afterFileEdit": "PostToolUse",
        "post_write_code": "PostToolUse",
        "post_run_command": "PostToolUse",
        "tool.execute.after": "PostToolUse",
        "PreCompact": "PreCompact",
        "PreCompress": "PreCompact",
        "Stop": "Stop",
        "stop": "Stop",
        "SessionEnd": "Stop",
        "TaskCancel": "Stop",
        "session.idle": "Stop",
        "PostInvocation": "PostInvocation",
    }
    return mapping.get(harness_event, "PostToolUse")


def _render_antigravity_grouped(
    spec: HarnessSpec,
    repo_path: Path,
    runtime_path: Path,
    startup_command: str,
    pre_invocation_command: str | None,
    workflow_guard_path: str | Path | None,
    python_exe: str,
) -> dict[str, Any]:
    ctx_group: dict[str, Any] = {
        "SessionStart": [
            {
                "type": "command",
                "command": startup_command,
                "timeout": spec.default_timeout_seconds,
            }
        ],
        "enabled": True,
    }
    if pre_invocation_command:
        ctx_group["PreInvocation"] = [
            {
                "type": "command",
                "command": pre_invocation_command,
                "timeout": spec.default_timeout_seconds,
            }
        ]
    wf_group: dict[str, Any] = {
        "enabled": True,
        "PostToolUse": [
            {
                "matcher": spec.tool_matcher,
                "hooks": [
                    {
                        "type": "command",
                        "command": build_capture_command(
                            runtime_path,
                            repo_path,
                            spec.harness_id,
                            "PostToolUse",
                            python_exe=python_exe,
                        ),
                        "timeout": spec.capture_timeout_seconds,
                    }
                ],
            }
        ],
    }
    if workflow_guard_path is not None:
        wf_group["PostInvocation"] = [
            {
                "type": "command",
                "command": shlex.join(
                    [
                        python_exe,
                        str(workflow_guard_path),
                        "-Event",
                        "PostInvocation",
                        "-Repo",
                        str(repo_path),
                        "-CheckpointInterval",
                        "30",
                    ]
                ),
                "timeout": spec.capture_timeout_seconds,
            }
        ]
    return {
        "anisguard-ordinary-chat-context-v1": ctx_group,
        "anisguard-workflow-checkpoints-v1": wf_group,
    }


def _claude_command(command: str) -> str:
    """Keep a missing script from blocking the owner.

    Claude Code treats exit code 2 as "block this prompt", and Python exits with
    2 when a script file is gone. Exit code 1 is reported without blocking.
    """
    return f"{command}{_CLAUDE_SUFFIX}"


def _split_hook_command(hook: Any, host: str) -> tuple[dict[str, str], list[str]]:
    """Split one hook into its leading environment and its arguments."""
    command = hook.get("command") if isinstance(hook, dict) else None
    suffix = _CLAUDE_SUFFIX if host == "claude_code" else ""
    if not isinstance(command, str) or not command.endswith(suffix):
        return {}, []
    try:
        words = shlex.split(command.removesuffix(suffix))
    except ValueError:
        # silent-fallback-allow: an owner's hook may use shell syntax that has
        # no plain word list; it is then simply not one of ours.
        return {}, []
    environment: dict[str, str] = {}
    if words[:1] == ["env"]:
        words = words[1:]
        while words and re.match(r"[A-Z][A-Z0-9_]*=", words[0]):
            name, _, value = words.pop(0).partition("=")
            environment[name] = value
    return environment, words


def _hook_target(words: list[str], host: str) -> tuple[str, str]:
    """Return the script and repository named by a command AnisGuard wrote."""
    program = re.split(r"[/\\]", words[0])[-1] if words else ""
    if not re.fullmatch(r"python[\d.]*(?:\.exe)?", program):
        return "", ""
    arguments = words[1:]
    for name, shape, options_follow in _HOOK_COMMANDS:
        found = dict(zip(shape, arguments, strict=False))
        fits = len(arguments) == len(shape) or (
            options_follow and len(arguments) > len(shape)
        )
        if (
            fits
            and all(
                k == v for k, v in zip(shape, arguments, strict=False) if k[0] != "<"
            )
            and Path(found["<script>"]).name == name
            and found.get("<host>", host) == host
        ):
            return found["<script>"], found["<repo>"]
    return "", ""


def is_managed_hook(hook: Any, repo: str | Path, host: str) -> bool:
    """Recognise only a command AnisGuard wrote for this repository.

    The whole command must have a shape AnisGuard writes, name this repository
    and use a script inside an AnisGuard installation. A release that has since
    been deleted still counts, because its hooks can no longer do anything.
    """
    script, bound = _hook_target(_split_hook_command(hook, host)[1], host)
    if not script or Path(bound) != Path(repo):
        return False
    folder = Path(script).parent
    installation = folder.parent
    return folder.name == "scripts" and (
        not installation.exists()
        or any((installation / name).is_file() for name in _ENGINE_FILES)
    )


def is_managed_claude_hook(hook: Any, repo: str | Path) -> bool:
    """Recognise only a Claude Code command AnisGuard wrote for this repository."""
    return is_managed_hook(hook, repo, "claude_code")


def without_managed_hooks(
    events: dict[str, list[Any]], repo: str | Path, host: str
) -> dict[str, list[Any]]:
    """Copy one event table without AnisGuard's hooks or the gaps they leave.

    An event holds hooks directly, or groups that each hold a list of hooks.
    """
    remaining: dict[str, list[Any]] = {}
    for event, groups in events.items():
        kept = []
        for group in groups:
            entries = group.get("hooks") if isinstance(group, dict) else None
            if not isinstance(entries, list):
                entries = []
            others = [e for e in entries if not is_managed_hook(e, repo, host)]
            if is_managed_hook(group, repo, host) or (entries and not others):
                continue
            changed = len(others) != len(entries)
            kept.append(copy.deepcopy({**group, "hooks": others} if changed else group))
        if kept or not groups:
            remaining[event] = kept
    return remaining


def detach_codex_hooks(settings: dict[str, Any], repo: str | Path) -> dict[str, Any]:
    """Return Codex's hook file without AnisGuard's hooks."""
    events = settings.get("hooks")
    if not isinstance(events, dict) or not all(
        isinstance(groups, list) for groups in events.values()
    ):
        return settings
    return {**settings, "hooks": without_managed_hooks(events, repo, "codex")}


def detach_antigravity_hooks(
    settings: dict[str, Any], repo: str | Path
) -> dict[str, Any]:
    """Return Antigravity's hook file without AnisGuard's hooks."""
    remaining: dict[str, Any] = {}
    for name, group in settings.items():
        if name == OWNER_CONTROL_HOOK:
            continue
        if not isinstance(group, dict):
            remaining[name] = group
            continue
        events = {k: v for k, v in group.items() if isinstance(v, list)}
        others = without_managed_hooks(events, repo, "antigravity")
        if events and not others and name.startswith("anisguard-"):
            continue
        remaining[name] = {
            key: others.get(key, value)
            for key, value in group.items()
            if key not in events or key in others
        }
    return remaining


def _managed_claude_hooks(settings: dict[str, Any], repo: str | Path) -> list[Any]:
    """Return AnisGuard's own hooks from a settings file of any shape."""
    hooks = settings.get("hooks")
    found = []
    for groups in hooks.values() if isinstance(hooks, dict) else ():
        for group in groups if isinstance(groups, list) else ():
            entries = group.get("hooks") if isinstance(group, dict) else None
            for hook in entries if isinstance(entries, list) else ():
                if is_managed_claude_hook(hook, repo):
                    found.append(hook)
    return found


def has_managed_claude_hooks(settings: dict[str, Any], repo: str | Path) -> bool:
    """Report whether AnisGuard has any hook in this settings file."""
    return bool(_managed_claude_hooks(settings, repo))


def claude_hook_environment(
    settings: dict[str, Any], repo: str | Path
) -> dict[str, str]:
    """Return the environment set by AnisGuard's own startup hook, if any."""
    environments = (
        _split_hook_command(hook, "claude_code")[0]
        for hook in _managed_claude_hooks(settings, repo)
    )
    return next((values for values in environments if values), {})


def is_managed_claude_server(entry: Any, repo: str | Path) -> bool:
    """Recognise only a server entry AnisGuard wrote for this repository."""
    env = entry.get("env") if isinstance(entry, dict) else None
    if not isinstance(env, dict) or entry.get("args") != ["mcp"]:
        return False
    command = Path(str(entry.get("command", "")))
    index = re.split(r"[/\\]", str(env.get("GEM_CORE_INDEX_PATH", "")))[-1]
    return (
        command.name in ("gem-core", "gem-core.exe")
        and env.get("ANISGUARD_RUNTIME_ROOT") == str(command.parent)
        and env.get("ANISGUARD_REPO_ROOT") == str(repo)
        and index == CLAUDE_INDEX
    )


def merge_claude_hooks(
    settings: dict[str, Any], rendered: dict[str, Any], repo: str | Path
) -> dict[str, Any]:
    """Replace AnisGuard's Claude Code hooks and keep every other setting."""
    existing = settings.get("hooks", {})
    if not isinstance(existing, dict) or not all(
        isinstance(groups, list) for groups in existing.values()
    ):
        raise ValueError("Claude Code hooks must be an object of lists")
    hooks = without_managed_hooks(existing, repo, "claude_code")
    for event, groups in rendered.get("hooks", {}).items():
        hooks[event] = [*hooks.get(event, []), *copy.deepcopy(groups)]
    merged = {**settings, "hooks": hooks}
    if not hooks:
        del merged["hooks"]
    return merged


def _render_nested_hooks(
    spec: HarnessSpec,
    repo_path: Path,
    runtime_path: Path,
    startup_command: str,
    python_exe: str,
) -> dict[str, Any]:
    hooks: dict[str, Any] = {}
    for ev in spec.startup_events:
        hook_item: dict[str, Any] = {
            "type": "command",
            "command": startup_command,
            "timeout": spec.default_timeout_seconds,
        }
        if spec.harness_id == "codex":
            hook_item["additionalContextLimit"] = 0
        if spec.harness_id == "claude_code":
            hook_item["command"] = _claude_command(startup_command)
        hooks[ev] = [{"hooks": [hook_item]}]
    for ev in spec.capture_events:
        cap_ev = _canonical_capture_event(ev)
        entry: dict[str, Any] = {
            "hooks": [
                {
                    "type": "command",
                    "command": build_capture_command(
                        runtime_path,
                        repo_path,
                        spec.harness_id,
                        cap_ev,
                        python_exe=python_exe,
                    ),
                    "timeout": spec.capture_timeout_seconds,
                }
            ]
        }
        if cap_ev == "PostToolUse":
            entry["matcher"] = spec.tool_matcher
        if spec.harness_id == "claude_code":
            capture = entry["hooks"][0]
            capture["command"] = _claude_command(capture["command"])
        hooks[ev] = [entry]
    return {"hooks": hooks}


def _render_cursor_flat(
    spec: HarnessSpec,
    repo_path: Path,
    runtime_path: Path,
    startup_command: str,
    python_exe: str,
) -> dict[str, Any]:
    hooks_flat: dict[str, list[dict[str, Any]]] = {}
    for ev in spec.startup_events:
        hooks_flat[ev] = [
            {"command": startup_command, "timeout": spec.default_timeout_seconds}
        ]
    for ev in spec.capture_events:
        cap_ev = _canonical_capture_event(ev)
        hooks_flat[ev] = [
            {
                "command": build_capture_command(
                    runtime_path,
                    repo_path,
                    spec.harness_id,
                    cap_ev,
                    python_exe=python_exe,
                ),
                "timeout": spec.capture_timeout_seconds,
            }
        ]
    return {"version": 1, "hooks": hooks_flat}


def _render_script_manifest(
    spec: HarnessSpec,
    repo_path: Path,
    runtime_path: Path,
    startup_command: str,
    python_exe: str,
) -> dict[str, Any]:
    events: dict[str, Any] = {}
    for ev in spec.startup_events:
        events[ev] = {
            "command": startup_command,
            "timeout": spec.default_timeout_seconds,
        }
    for ev in spec.capture_events:
        cap_ev = _canonical_capture_event(ev)
        events[ev] = {
            "command": build_capture_command(
                runtime_path,
                repo_path,
                spec.harness_id,
                cap_ev,
                python_exe=python_exe,
            ),
            "timeout": spec.capture_timeout_seconds,
        }
    return {
        "schema_version": 1,
        "harness": spec.harness_id,
        "events": events,
    }


def render_harness_hooks(
    harness_id: str,
    repo: str | Path,
    runtime: str | Path,
    *,
    startup_command: str,
    pre_invocation_command: str | None = None,
    workflow_guard_path: str | Path | None = None,
    python_exe: str = "python3",
) -> dict[str, Any]:
    """Render a canonical hooks document for any registered harness."""
    spec = get_harness_spec(harness_id)
    repo_path = Path(repo)
    runtime_path = Path(runtime)
    if spec.hook_schema_style == "antigravity_grouped":
        return _render_antigravity_grouped(
            spec,
            repo_path,
            runtime_path,
            startup_command,
            pre_invocation_command,
            workflow_guard_path,
            python_exe,
        )
    if spec.hook_schema_style == "nested_hooks_object":
        return _render_nested_hooks(
            spec, repo_path, runtime_path, startup_command, python_exe
        )
    if spec.hook_schema_style == "cursor_flat_events":
        return _render_cursor_flat(
            spec, repo_path, runtime_path, startup_command, python_exe
        )
    return _render_script_manifest(
        spec, repo_path, runtime_path, startup_command, python_exe
    )


def _rewrite_capture_commands_in_place(obj: Any, runtime_prefix: str) -> int:
    """Recursively update sealed runtime paths for hook_capture.py commands."""
    updated = 0
    if isinstance(obj, dict):
        cmd = obj.get("command")
        if isinstance(cmd, str) and "hook_capture.py" in cmd:
            new_cmd, n = _RELEASE_PATH_RE.subn(
                lambda m: f"{runtime_prefix}{m.group(2)}", cmd
            )
            if n > 0 and new_cmd != cmd:
                obj["command"] = new_cmd
                updated += n
        for val in obj.values():
            updated += _rewrite_capture_commands_in_place(val, runtime_prefix)
    elif isinstance(obj, list):
        for item in obj:
            updated += _rewrite_capture_commands_in_place(item, runtime_prefix)
    return updated


def update_capture_runtime_paths(
    doc: dict[str, Any], runtime: str | Path
) -> tuple[dict[str, Any], int]:
    """Return a copy of hooks doc with hook_capture.py pinned to the new runtime."""
    cloned = copy.deepcopy(doc)
    prefix = str(Path(runtime).resolve()).rstrip("/") + "/"
    count = _rewrite_capture_commands_in_place(cloned, prefix)
    return cloned, count


def detect_installed_harnesses(
    repo: str | Path,
    *,
    home: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Read-only detection of configured hook harness files in workspace and user home."""
    repo_root = Path(repo).resolve()
    user_home = Path(home).resolve() if home is not None else Path.home()
    found: list[dict[str, Any]] = []
    for spec in HOOK_HARNESSES.values():
        ws_path = repo_root / spec.workspace_config_relpath
        home_path = user_home / spec.user_config_relpath
        ws_exists = ws_path.is_file() and not ws_path.is_symlink()
        home_exists = home_path.is_file() and not home_path.is_symlink()
        if not ws_exists and not home_exists:
            continue
        found.append(
            {
                "harness_id": spec.harness_id,
                "display_name": spec.display_name,
                "workspace_present": ws_exists,
                "workspace_path": str(ws_path) if ws_exists else None,
                "user_present": home_exists,
                "user_path": str(home_path) if home_exists else None,
                "supports_pre_invocation_dedup": spec.supports_pre_invocation_dedup,
                "supports_post_compaction_reset": spec.supports_post_compaction_reset,
            }
        )
    return found
