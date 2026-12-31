#pragma once
// AnisGuard C++17 Core Module: Indexed Directory Exclusion Boundary
// Keeps ephemeral runtime releases, qualification fixtures, rollback dumps,
// release archives, and test artifacts out of the live source index.

#include <algorithm>
#include <cctype>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <mutex>
#include <set>
#include <string>
#include <unordered_map>
#include <vector>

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

// Per-repository .anisguardignore support (bounded <= 32 KB, non-symlink regular file).
// Cached by canonical repo root + (mtime, size) so directory/file walks stay O(1).
struct RepoIgnoreRules {
    bool filePresent = false;
    uintmax_t fileSize = 0;
    long long mtimeTicks = 0;
    std::vector<std::string> dirPrefixes;    // normalized lowercase relative prefixes (no trailing '/')
    std::vector<std::string> exactRelPaths;  // normalized lowercase relative paths
    std::vector<std::string> componentNames; // single-segment names (dir or filename)
    std::vector<std::string> suffixes;       // simple "*.ext" lowercase suffixes
};

inline std::string normalizeLowerRelPath(const std::filesystem::path& relative) {
    std::string s = relative.generic_u8string();
    std::transform(s.begin(), s.end(), s.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    while (s.size() >= 2 && s[0] == '.' && s[1] == '/') s.erase(0, 2);
    while (!s.empty() && s.front() == '/') s.erase(0, 1);
    while (!s.empty() && s.back() == '/') s.pop_back();
    return s;
}

inline RepoIgnoreRules parseRepoIgnoreFile(const std::filesystem::path& ignorePath,
                                           uintmax_t fileSize,
                                           long long mtimeTicks) {
    RepoIgnoreRules rules;
    rules.filePresent = true;
    rules.fileSize = fileSize;
    rules.mtimeTicks = mtimeTicks;
    if (fileSize == 0 || fileSize > 32 * 1024) return rules;
    std::ifstream in(ignorePath, std::ios::binary);
    if (!in.is_open()) return rules;
    std::string raw(static_cast<size_t>(fileSize), '\0');
    in.read(raw.data(), static_cast<std::streamsize>(fileSize));
    raw.resize(static_cast<size_t>(in.gcount()));

    size_t pos = 0;
    while (pos < raw.size()) {
        size_t end = raw.find('\n', pos);
        if (end == std::string::npos) end = raw.size();
        std::string line = raw.substr(pos, end - pos);
        pos = (end < raw.size()) ? end + 1 : raw.size();
        if (!line.empty() && line.back() == '\r') line.pop_back();
        const size_t firstNonSpace = line.find_first_not_of(" \t");
        if (firstNonSpace == std::string::npos) continue;
        line.erase(0, firstNonSpace);
        if (line.empty() || line[0] == '#' || line[0] == '!') continue;
        const size_t lastNonSpace = line.find_last_not_of(" \t");
        if (lastNonSpace != std::string::npos) line.erase(lastNonSpace + 1);
        std::replace(line.begin(), line.end(), '\\', '/');
        std::transform(line.begin(), line.end(), line.begin(),
                       [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        while (line.size() >= 2 && line[0] == '.' && line[1] == '/') line.erase(0, 2);
        while (!line.empty() && line.front() == '/') line.erase(0, 1);
        const bool explicitDir = (!line.empty() && line.back() == '/');
        while (!line.empty() && line.back() == '/') line.pop_back();
        if (line.empty() || line.find("..") != std::string::npos) continue;
        if (line.size() >= 2 && line[0] == '*' && line.find('/', 1) == std::string::npos &&
            line.find('*', 1) == std::string::npos) {
            rules.suffixes.push_back(line.substr(1));
        } else if (line.find('/') != std::string::npos) {
            rules.dirPrefixes.push_back(line);
            if (!explicitDir) rules.exactRelPaths.push_back(line);
        } else {
            rules.componentNames.push_back(line);
        }
    }
    return rules;
}

inline RepoIgnoreRules loadRepoIgnoreRules(const std::filesystem::path& repoRoot) {
    static std::mutex cacheMu;
    static std::unordered_map<std::string, RepoIgnoreRules> cache;

    std::error_code ec;
    const std::filesystem::path ignorePath = repoRoot / ".anisguardignore";
    const auto st = std::filesystem::symlink_status(ignorePath, ec);
    const bool present = !ec && !std::filesystem::is_symlink(st) && std::filesystem::is_regular_file(st);
    uintmax_t sz = 0;
    long long ticks = 0;
    if (present) {
        sz = std::filesystem::file_size(ignorePath, ec);
        if (ec) sz = 0;
        const auto mt = std::filesystem::last_write_time(ignorePath, ec);
        if (!ec) ticks = mt.time_since_epoch().count();
    }

    const std::string key = repoRoot.u8string();
    std::lock_guard<std::mutex> lock(cacheMu);
    auto it = cache.find(key);
    if (it != cache.end() &&
        it->second.filePresent == present &&
        it->second.fileSize == sz &&
        it->second.mtimeTicks == ticks) {
        return it->second;
    }
    if (cache.size() >= 32) cache.clear();
    RepoIgnoreRules fresh = present ? parseRepoIgnoreFile(ignorePath, sz, ticks) : RepoIgnoreRules{};
    cache[key] = fresh;
    return fresh;
}

inline bool shouldSkipByRepoIgnore(const std::filesystem::path& relative,
                                   const std::filesystem::path& repoRoot) {
    if (relative.empty() || repoRoot.empty()) return false;
    const RepoIgnoreRules rules = loadRepoIgnoreRules(repoRoot);
    if (!rules.filePresent) return false;
    if (rules.dirPrefixes.empty() && rules.exactRelPaths.empty() &&
        rules.componentNames.empty() && rules.suffixes.empty()) {
        return false;
    }
    const std::string norm = normalizeLowerRelPath(relative);
    if (norm.empty()) return false;

    for (const auto& exact : rules.exactRelPaths) {
        if (norm == exact) return true;
    }
    for (const auto& prefix : rules.dirPrefixes) {
        if (norm == prefix ||
            (norm.size() > prefix.size() &&
             norm.compare(0, prefix.size(), prefix) == 0 &&
             norm[prefix.size()] == '/')) {
            return true;
        }
    }
    if (!rules.componentNames.empty()) {
        for (const auto& comp : relative) {
            const std::string part = lowerUtf8Component(comp);
            for (const auto& name : rules.componentNames) {
                if (part == name) return true;
            }
        }
    }
    if (!rules.suffixes.empty()) {
        const std::string leaf = lowerUtf8Component(relative.filename());
        for (const auto& suf : rules.suffixes) {
            if (leaf.size() >= suf.size() &&
                leaf.compare(leaf.size() - suf.size(), suf.size(), suf) == 0) {
                return true;
            }
        }
    }
    return false;
}
