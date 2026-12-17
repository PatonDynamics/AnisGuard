#pragma once
// AnisGuard C++17 Core Module: Indexed Directory Exclusion Boundary
// Keeps ephemeral runtime releases, qualification fixtures, rollback dumps,
// release archives, and test artifacts out of the live source index.

#include <algorithm>
#include <cctype>
#include <filesystem>
#include <iterator>
#include <set>
#include <string>

inline std::string lowerUtf8Component(const std::filesystem::path& p) {
    std::string part = p.u8string();
    std::transform(part.begin(), part.end(), part.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return part;
}

inline bool shouldSkipGeneratedSubtree(const fs::path& relative) {
    if (relative.empty()) return false;
    for (const auto& component : relative) {
        const std::string part = lowerUtf8Component(component);
        if (part == "test-results" || part == "playwright-report" ||
            part == "blob-report" || part == "release-bundle") {
            return true;
        }
    }
    auto it = relative.begin();
    const std::string first = lowerUtf8Component(*it);
    if (first == "tools") {
        auto secondIt = std::next(it);
        if (secondIt != relative.end()) {
            const std::string second = lowerUtf8Component(*secondIt);
            auto thirdIt = std::next(secondIt);
            if (second == "source-lens" && thirdIt != relative.end()) {
                const std::string third = lowerUtf8Component(*thirdIt);
                if (third == "engines") return true;
            }
        }
    }
    if (first == "ui") {
        auto nextIt = std::next(it);
        if (nextIt != relative.end()) {
            if (lowerUtf8Component(*nextIt) == "vendor") return true;
        }
    }
    if (first == "runtime") {
        auto nextIt = std::next(it);
        if (nextIt != relative.end()) {
            const std::string second = lowerUtf8Component(*nextIt);
            if (second == "releases" || second == "qualification" || second == "qualifications") return true;
        }
    }
    if (first == ".agents") {
        auto nextIt = std::next(it);
        if (nextIt != relative.end()) {
            const std::string second = lowerUtf8Component(*nextIt);
            if (second == "runtime" || second == "recovery" || second == "backups" ||
                second == "receipts" || second == "cache" || second == "tmp") {
                return true;
            }
            if (second == "working") {
                auto thirdIt = std::next(nextIt);
                if (thirdIt != relative.end()) {
                    const std::string third = lowerUtf8Component(*thirdIt);
                    if (third == "receipts" || third == "ordinary-activity" ||
                        third == "liaison-receipts-v1" || third == "liaison-host-v1" ||
                        third == "conversation-insight-receipts") {
                        return true;
                    }
                }
            }
        }
    }
    return false;
}

inline bool shouldSkipLogsCaptureSubtree(const fs::path& candidate, const fs::path& relative) {
    bool withinLogs = false;
    std::string previous;
    for (const auto& component : relative) {
        std::string part = lowerUtf8Component(component);
        if (!withinLogs) {
            if (part == "logs") {
                withinLogs = true;
            }
            previous = std::move(part);
            continue;
        }
        if (part.rfind("codex-system-diagnosis-", 0) == 0 ||
            part.rfind("codex-message-diagnosis-", 0) == 0 ||
            part.rfind("codex-panel-diagnosis-", 0) == 0 ||
            part == "old-cli-schema" ||
            (previous == "implementation" && part == "fallback")) {
            return true;
        }
        previous = std::move(part);
    }
    if (!withinLogs) return false;

    const std::string name = lowerUtf8Component(candidate.filename());
    if (name == "rollback" || name.rfind("rollback-", 0) == 0 ||
        name == "native-mcp-startup-repair" || name == "native-runtime" ||
        name.rfind("codex-system-diagnosis-", 0) == 0 ||
        name.rfind("codex-message-diagnosis-", 0) == 0 ||
        name == "old-cli-schema") {
        return true;
    }
    static const std::set<std::string> capturedRuntimeDirectories = {
        "extensions", "isolated-extensions", "isolated-editor-profile",
        "test-profile", "owner-state-backup"
    };
    return capturedRuntimeDirectories.count(name) > 0;
}
