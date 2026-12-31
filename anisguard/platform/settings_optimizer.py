"""Apply and verify managed VS Code settings without replacing unrelated settings."""

import os
import re
import sys


def strip_comments(text):
    """Remove JSONC comments, UTF-8 BOM, and trailing commas without changing quoted strings."""
    if not text:
        return text
    if text.startswith("\ufeff"):
        text = text[1:]
    comment_pattern = r'("(?:\\.|[^"\\])*")|(/\*(?:[^*]|\*(?!/))*\*/|//.*)'

    def replace_comment(match):
        return match.group(1) if match.group(1) else ""

    no_comments = re.sub(comment_pattern, replace_comment, text)
    # Remove JSONC trailing commas before `}` or `]` while keeping quoted strings untouched.
    trailing_comma_pattern = r'("(?:\\.|[^"\\])*")|,(?=\s*[}\]])'

    def replace_comma(match):
        return match.group(1) if match.group(1) else ""

    return re.sub(trailing_comma_pattern, replace_comma, no_comments)


def _require_dict_setting(settings, key):
    value = settings.get(key)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{key} must be a JSON object")
    return dict(value)


def get_all_settings_paths():
    """Locate supported VS Code, VSCodium, and Antigravity settings files."""
    home = os.path.abspath(
        os.environ.get("ANISGUARD_USER_HOME", os.path.expanduser("~"))
    )
    paths = []
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA") or os.path.join(home, "AppData", "Roaming")
        paths.append(os.path.join(appdata, "Code", "User", "settings.json"))
        paths.append(os.path.join(appdata, "VSCodium", "User", "settings.json"))
    elif sys.platform == "darwin":
        paths.append(
            os.path.join(home, "Library/Application Support/Code/User/settings.json")
        )
        paths.append(
            os.path.join(
                home, "Library/Application Support/VSCodium/User/settings.json"
            )
        )
    else:
        paths.append(os.path.join(home, ".config/Code/User/settings.json"))
        paths.append(os.path.join(home, ".config/VSCodium/User/settings.json"))

    paths.append(os.path.join(home, ".gemini/User/settings.json"))
    return paths


def _apply_workspace_visibility(settings, config, profile_kind):
    """Apply one workspace search, watcher and Copilot visibility policy."""
    search_exclude = _require_dict_setting(settings, "search.exclude")
    watcher_exclude = _require_dict_setting(settings, "files.watcherExclude")
    excludes = [
        "**/node_modules",
        "**/bower_components",
        "**/.git",
        "**/tmp",
        "**/temp",
        "**/dist",
        "**/build",
        "**/archive",
    ]
    if profile_kind == "antigravity":
        # Instructions and skills under .agents remain discoverable. Raw
        # memory is supplied through the scoped MCP tool instead of broad
        # native search.
        excludes.append("**/.agents/memory")
    else:
        excludes.extend(["**/docs", "**/.agents"])

    for path in excludes:
        search_exclude[path] = True

    if config.get("cb-watchers", True):
        for path in excludes:
            watcher_exclude[path + ("/*" if path == "**/.git" else "/**")] = True
    else:
        for path in excludes:
            watcher_exclude.pop(path + ("/*" if path == "**/.git" else "/**"), None)

    settings["search.exclude"] = search_exclude
    settings["files.watcherExclude"] = watcher_exclude
    settings["search.followSymlinks"] = not config.get("cb-symlinks", True)

    if profile_kind != "antigravity":
        file_associations = _require_dict_setting(settings, "files.associations")
        file_associations["**/.agents/**"] = "copilot-ignored"
        file_associations["**/archive/**"] = "copilot-ignored"
        file_associations["**/docs/**"] = "copilot-ignored"
        settings["files.associations"] = file_associations

        raw_copilot_enable = settings.get("github.copilot.enable")
        if raw_copilot_enable is None:
            copilot_enable = {}
        elif isinstance(raw_copilot_enable, bool):
            copilot_enable = {"*": raw_copilot_enable}
        elif isinstance(raw_copilot_enable, dict):
            copilot_enable = dict(raw_copilot_enable)
        else:
            raise ValueError("github.copilot.enable must be a JSON object or boolean")
        copilot_enable["copilot-ignored"] = False
        settings["github.copilot.enable"] = copilot_enable


def apply_vscode_optimizations(
    settings,
    config=None,
    enable_completions=True,
    disable_telemetry=True,
    manual_completions=False,
    profile_kind="ide",
):
    """Return a bounded profile for an IDE shell or Antigravity 2.x app."""
    advanced = settings.get("github.copilot.advanced", {})
    if not isinstance(advanced, dict):
        raise ValueError("github.copilot.advanced must be a JSON object")
    # Validate before changing any setting, and preserve owner authentication
    # preferences and other advanced keys when updating this one choice.
    advanced = dict(advanced)
    if config is None:
        config = {}

    manual = config.get("cb-manualcompletions", manual_completions)
    if not enable_completions or manual:
        settings["github.copilot.editor.delay"] = 999999
        settings["github.copilot.editor.enableAutoCompletions"] = False
    else:
        settings["github.copilot.editor.delay"] = 500
        settings["github.copilot.editor.enableAutoCompletions"] = True

    if profile_kind == "antigravity":
        # Antigravity 2.x chooses tools and context inside a named Project.
        # Do not starve that project-scoped harness merely because the user
        # disabled Copilot indexing in conventional IDE shells.
        advanced["workspaceIndexing"] = True
        settings["github.copilot.chat.localIndex.enabled"] = True
    else:
        advanced["workspaceIndexing"] = not config.get("cb-wsindex", True)
        settings["github.copilot.chat.localIndex.enabled"] = not config.get(
            "cb-localindex", True
        )
    settings["github.copilot.advanced"] = advanced

    disable_telemetry = config.get("cb-telemetry", disable_telemetry)
    if disable_telemetry:
        settings["telemetry.telemetryLevel"] = "off"
    else:
        settings.pop("telemetry.telemetryLevel", None)

    _apply_workspace_visibility(settings, config, profile_kind)

    # Repository-scoped agents remain available; global locations are blocked.
    settings["chat.useClaudeSkills"] = True
    settings["chat.useAgentSkills"] = True
    settings["chat.useNestedAgentsMdFiles"] = False
    settings["chat.useAgentsMdFile"] = True

    instruction_locations = _require_dict_setting(
        settings, "chat.instructionsFilesLocations"
    )
    instruction_locations[".github/instructions"] = True
    instruction_locations["~/.claude/rules"] = False
    settings["chat.instructionsFilesLocations"] = instruction_locations

    agent_locations = _require_dict_setting(settings, "chat.agentFilesLocations")
    agent_locations[".github/agents"] = True
    agent_locations["~/.claude/agents"] = False
    agent_locations["~/.copilot/agents"] = False
    settings["chat.agentFilesLocations"] = agent_locations

    settings["github.copilot.chat.agent.backgroundTodoAgent.enabled"] = False
    return settings
