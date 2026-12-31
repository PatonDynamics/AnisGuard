#pragma once
// AnisGuard C++17 Core Module: Continuous Soft Multi-Feature Ranker + PDGD Weights
// Replaces brittle binary keyword cliffs with continuous Zoekt BM25F field scoring,
// SourceLens AST Personalized PageRank, FlyHash sparse WTA similarity, smooth
// file-category priors, and PDGD-learnable weights from unified-learning-v1.json.

#include <algorithm>
#include <array>
#include <atomic>
#include <cctype>
#include <cerrno>
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <mutex>
#include <new>
#include <sstream>
#include <string>
#include <string_view>
#include <tuple>
#include <unordered_map>
#include <unordered_set>
#include <vector>
#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

#include "compiled_tier_circuit.hpp"
#include "flyhash_experiment.hpp"
#include "graph_pagerank.hpp"
#include "static_embeddings.hpp"

namespace anisguard_v3 {

constexpr size_t kFeatureDim = 8;
// Feature slots:
// 0: bm25_norm           - normalized lexical BM25 score
// 1: path_symbol_norm    - Zoekt BM25F path/filename + symbol-definition match
// 2: query_coverage_norm - Zoekt multi-atom distinct query token coverage
// 3: ast_ppr_norm        - bidirectional SourceLens AST Personalized PageRank
// 4: hela_assoc_norm     - normalized HeLa associative memory contribution
// 5: role_suitability    - continuous soft file-category suitability
// 6: flyhash_sim_norm    - FlyHash 1024-bit WTA associative similarity
// 7: outcome_path_prior  - reversible path outcome boost from unified-learning-v1.json

struct PdgdWeights {
    std::array<double, kFeatureDim> w = {
        0.38, // bm25_norm
        0.25, // path_symbol_norm
        0.15, // query_coverage_norm
        0.09, // ast_ppr_norm
        0.08, // hela_assoc_norm
        0.08, // role_suitability
        0.07, // flyhash_sim_norm
        0.18  // outcome_path_prior
    };
};

inline std::string trimLowerEnv(const char* raw) {
    if (!raw || !*raw) return "";
    std::string out(raw);
    const size_t first = out.find_first_not_of(" \t\r\n");
    if (first == std::string::npos) return "";
    const size_t last = out.find_last_not_of(" \t\r\n");
    out = out.substr(first, last - first + 1);
    std::transform(out.begin(), out.end(), out.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return out;
}

inline bool envFlagEnabled(const char* name, bool defaultValue = true) {
    const std::string v = trimLowerEnv(std::getenv(name));
    if (v.empty()) return defaultValue;
    return v != "0" && v != "false" && v != "off" && v != "no";
}

inline bool envFlagTruthy(const char* name) {
    const std::string v = trimLowerEnv(std::getenv(name));
    return v == "1" || v == "true" || v == "yes" || v == "on";
}

inline bool parsePdgdWeightsArray(const std::string& body, std::array<double, kFeatureDim>& out) {
    const size_t valStart = findTopLevelJsonKeyValueStart(body, "pdgd_weights");
    if (valStart == std::string_view::npos || valStart >= body.size() || body[valStart] != '[') return false;
    const size_t close = body.find(']', valStart);
    if (close == std::string::npos) return false;
    // Fast zero-regex numeric array parser.
    size_t count = 0;
    std::array<double, kFeatureDim> parsed{};
    const char* p = body.c_str() + valStart + 1;
    const char* end = body.c_str() + close;
    while (p < end) {
        while (p < end && (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n' || *p == ',')) ++p;
        if (p >= end) break;
        char* next = nullptr;
        const double v = std::strtod(p, &next);
        if (next == p || !std::isfinite(v)) return false;
        if (count >= kFeatureDim) return false;
        parsed[count++] = std::max(0.01, std::min(1.25, v));
        p = next;
    }
    if (count != kFeatureDim) return false;
    out = parsed;
    return true;
}

inline bool isCompatibleSchemaVersion(const std::string& body) {
    const size_t svPos = findTopLevelJsonKeyValueStart(body, "schema_version");
    if (svPos == std::string_view::npos) return true; // Backwards-compatible with minimal test fixtures
    char* endp = nullptr;
    const long sv = std::strtol(body.c_str() + svPos, &endp, 10);
    return endp > body.c_str() + svPos && sv == 1L;
}

inline int parseJsonNonNegIntField(const std::string& body, const char* key) {
    if (!key) return 0;
    const size_t posStart = findTopLevelJsonKeyValueStart(body, key);
    if (posStart == std::string_view::npos || posStart >= body.size()) return 0;
    size_t pos = posStart;
    int value = 0;
    bool any = false;
    while (pos < body.size() && body[pos] >= '0' && body[pos] <= '9') {
        any = true;
        value = std::min(1000000, value * 10 + (body[pos] - '0'));
        ++pos;
    }
    return any ? value : 0;
}

inline double parseJsonDoubleFromSection(
    std::string_view objView,
    const char* key,
    double defaultValue,
    double minVal,
    double maxVal
) {
    if (!key || objView.empty()) return defaultValue;
    const size_t valStart = findTopLevelJsonKeyValueStart(objView, key);
    if (valStart == std::string_view::npos || valStart >= objView.size()) return defaultValue;
    // Copy bounded numeric prefix so std::strtod handles scientific notation (e.g. 1.6e1) safely.
    const size_t maxNumLen = std::min<size_t>(64, objView.size() - valStart);
    std::string numBuf(objView.substr(valStart, maxNumLen));
    char* endp = nullptr;
    const double v = std::strtod(numBuf.c_str(), &endp);
    if (endp == numBuf.c_str() || !std::isfinite(v)) return defaultValue;
    return std::max(minVal, std::min(maxVal, v));
}

inline double parseJsonDoubleField(
    const std::string& body,
    const char* key,
    double defaultValue,
    double minVal,
    double maxVal
) {
    if (!key) return defaultValue;
    // Check inside top-level "memory_factors" object first (canonical schema location),
    // then fall back to top-level key for legacy flat fixtures.
    const size_t mfStart = findTopLevelJsonKeyValueStart(body, "memory_factors");
    if (mfStart != std::string_view::npos && mfStart < body.size() && body[mfStart] == '{') {
        size_t pos = mfStart;
        int depth = 0;
        bool inStr = false;
        while (pos < body.size()) {
            const char c = body[pos++];
            if (inStr) {
                if (c == '\\') { if (pos < body.size()) ++pos; }
                else if (c == '"') inStr = false;
            } else {
                if (c == '"') inStr = true;
                else if (c == '{') ++depth;
                else if (c == '}') {
                    if (--depth == 0) {
                        const std::string_view mfObj(body.data() + mfStart, pos - mfStart);
                        if (findTopLevelJsonKeyValueStart(mfObj, key) != std::string_view::npos) {
                            return parseJsonDoubleFromSection(mfObj, key, defaultValue, minVal, maxVal);
                        }
                        break;
                    }
                }
            }
        }
    }
    return parseJsonDoubleFromSection(body, key, defaultValue, minVal, maxVal);
}

inline fs::path resolveGlobalPdgdPriorPath() {
    if (!envFlagEnabled("ANISGUARD_GLOBAL_PDGD_ENABLE", true)) return fs::path();
    const char* disabled = std::getenv("ANISGUARD_GLOBAL_PDGD_DISABLE");
    if (disabled && std::string_view(disabled) == "1") return fs::path();
#ifdef _WIN32
    const char* home = std::getenv("USERPROFILE");
#else
    const char* home = std::getenv("HOME");
#endif
    const char* explicitPath = std::getenv("ANISGUARD_GLOBAL_PDGD_PATH");
    if (explicitPath && *explicitPath) {
        std::string raw(explicitPath);
        if (raw == "~" && home && *home) return fs::path(home);
        if (raw.size() >= 2 && raw[0] == '~' && (raw[1] == '/' || raw[1] == '\\') && home && *home) {
            return fs::path(home) / fs::u8path(raw.substr(2));
        }
        return fs::u8path(raw);
    }
    if (!home || !*home) return fs::path();
    return fs::path(home) / ".anisguard" / "learning" / "global_pdgd_prior.json";
}

inline bool loadGlobalPdgdPrior(PdgdWeights& outWeights, int& outGlobalUpdates) {
    static std::mutex cacheMu;
    static fs::path cachedGlobalPath;
    static std::filesystem::file_time_type cachedGlobalMtime{};
    static uintmax_t cachedGlobalSize = 0;
    static bool cachedGlobalValid = false;
    static PdgdWeights cachedGlobalWeights;
    static int cachedGlobalCount = 0;

    const fs::path globalPath = resolveGlobalPdgdPriorPath();
    if (globalPath.empty()) return false;
    if (isUnifiedLearningSymlink(globalPath)) return false;
    std::error_code ec;
    const fs::file_status st = fs::symlink_status(globalPath, ec);
    if (ec || fs::is_symlink(st) || !fs::is_regular_file(st)) return false;
    constexpr uintmax_t kMaxGlobalPriorBytes = 2ULL * 1024ULL * 1024ULL;
    const uintmax_t fsize = fs::file_size(globalPath, ec);
    if (ec || fsize == 0 || fsize > kMaxGlobalPriorBytes) return false;
    const auto mtime = fs::last_write_time(globalPath, ec);
    if (ec) return false;
    {
        std::lock_guard<std::mutex> lock(cacheMu);
        if (globalPath == cachedGlobalPath && mtime == cachedGlobalMtime && fsize == cachedGlobalSize) {
            if (!cachedGlobalValid) return false;
            outWeights = cachedGlobalWeights;
            outGlobalUpdates = cachedGlobalCount;
            return true;
        }
    }

    PdgdWeights fresh;
    bool valid = false;
    int globalUpdates = 0;
    std::ifstream in(globalPath, std::ios::binary);
    if (in) {
        std::string body(static_cast<size_t>(fsize), '\0');
        in.read(body.data(), static_cast<std::streamsize>(body.size()));
        const std::streamsize got = in.gcount();
        if (got > 0) {
            body.resize(static_cast<size_t>(got));
            if (isCompatibleSchemaVersion(body) && parsePdgdWeightsArray(body, fresh.w)) {
                globalUpdates = parseJsonNonNegIntField(body, "global_updates");
                valid = true;
            }
        }
    }
    {
        std::lock_guard<std::mutex> lock(cacheMu);
        cachedGlobalPath = globalPath;
        cachedGlobalMtime = mtime;
        cachedGlobalSize = fsize;
        cachedGlobalValid = valid;
        cachedGlobalWeights = fresh;
        cachedGlobalCount = globalUpdates;
    }
    if (!valid) return false;
    outWeights = fresh;
    outGlobalUpdates = globalUpdates;
    return true;
}

inline PdgdWeights loadPdgdWeights(const fs::path& repositoryRoot) {
    const PdgdWeights defaults;
    PdgdWeights prior = defaults;
    int globalUpdates = 0;
    const bool hasGlobalPrior = loadGlobalPdgdPrior(prior, globalUpdates) && globalUpdates > 0;
    if (!hasGlobalPrior) prior = defaults;

    if (repositoryRoot.empty()) return prior;
    const auto snap = loadUnifiedLearningSnapshotShared(repositoryRoot);
    if (!snap || !snap->valid || !snap->hasPdgdWeights) return prior;
    PdgdWeights local;
    local.w = snap->pdgdWeights;
    const int localUpdates = snap->pdgdUpdates;
    const double priorStrength = snap->pdgdPriorStrength;

    if (!hasGlobalPrior) return local;
    if (localUpdates <= 0) return prior;

    // Hierarchical empirical-Bayes shrinkage: local repo weights smoothly override
    // the 8-float global search prior as verified local PDGD updates accumulate.
    const double alpha = static_cast<double>(localUpdates) / (static_cast<double>(localUpdates) + priorStrength);
    PdgdWeights blended;
    for (size_t i = 0; i < kFeatureDim; ++i) {
        blended.w[i] = (1.0 - alpha) * prior.w[i] + alpha * local.w[i];
    }
    return blended;
}

inline std::string relativeRepoPath(const std::string& fullPath,
                                    const fs::path& repositoryRoot,
                                    const std::string& rootPrefix) {
    if (!rootPrefix.empty() && fullPath.size() > rootPrefix.size() &&
        fullPath.compare(0, rootPrefix.size(), rootPrefix) == 0) {
        return fullPath.substr(rootPrefix.size());
    }
    if (!repositoryRoot.empty()) {
        std::string rel = fs::path(fullPath).lexically_relative(repositoryRoot).generic_string();
        if (!rel.empty() && rel.rfind("..", 0) != 0) return rel;
    }
    return fullPath;
}

struct QueryIntentSignals {
    bool asksMemory = false;
    bool asksHistory = false;
    bool asksTests = false;
    bool asksDocsOrLedger = false;
    bool asksCodeTrace = false;
    std::vector<std::string> highSignalTokens;
    std::unordered_set<std::string> tokenSet;
};

inline QueryIntentSignals analyzeQueryIntent(const std::string& queryText) {
    QueryIntentSignals sig;
    const auto rawTokens = tokenize(queryText);
    const std::string lower = lowerEvidenceText(queryText);

    static const std::unordered_set<std::string> strongMemoryTerms = {
        "genesis", "episodic", "checkpoint", "checkpoints"
    };
    static const std::unordered_set<std::string> softMemoryTerms = {
        "memory", "core", "decision", "decisions", "rules", "architecture", "architectural"
    };
    static const std::unordered_set<std::string> codeTraceTerms = {
        "trace", "caller", "handler", "function", "class", "classes", "method",
        "methods", "component", "endpoint", "route", "routes", "server", "client",
        "script", "scripts", "parse", "serialize", "validate", "dispatch",
        "config", "configuration", "python", "cpp", "include", "import", "imports",
        "sqlite", "module", "header", "router", "hook", "hooks", "worker",
        "terminal", "mcp", "index", "mmap", "api", "schema", "query",
        "error", "exception", "bug", "fix", "crash", "refactor"
    };
    static const std::unordered_set<std::string> strongHistoryTerms = {
        "historical", "history", "chronology", "archival", "milestones",
        "timeline", "evolution", "earlier", "audit", "trail"
    };
    static const std::unordered_set<std::string> testTerms = {
        "test", "tests", "pytest", "vitest", "playwright", "spec", "assert", "fixture"
    };
    static const std::unordered_set<std::string> ledgerTerms = {
        "ledger", "roadmap", "checklist", "benchmark", "readme", "json"
    };

    size_t historyHits = 0;
    size_t strongMemoryHits = 0;
    size_t softMemoryHits = 0;
    size_t codeTraceHits = 0;
    for (const auto& t : rawTokens) {
        if (t.size() < 2 || isEnglishStopWord(t)) continue;
        if (sig.tokenSet.insert(t).second) {
            sig.highSignalTokens.push_back(t);
        }
        if (strongMemoryTerms.count(t)) ++strongMemoryHits;
        if (softMemoryTerms.count(t)) ++softMemoryHits;
        if (codeTraceTerms.count(t)) ++codeTraceHits;
        if (strongHistoryTerms.count(t)) ++historyHits;
        if (testTerms.count(t)) sig.asksTests = true;
        if (ledgerTerms.count(t)) sig.asksDocsOrLedger = true;
    }

    const bool explicitMemoryPhrase =
        lower.find("project genesis") != std::string::npos ||
        lower.find("core memory") != std::string::npos ||
        lower.find("episodic memory") != std::string::npos ||
        lower.find("architectural rules") != std::string::npos ||
        lower.find("core architectural") != std::string::npos ||
        lower.find("decision record") != std::string::npos;

    sig.asksCodeTrace = codeTraceHits >= 2 ||
        (codeTraceHits >= 1 && strongMemoryHits == 0 && !explicitMemoryPhrase);
    sig.asksMemory = explicitMemoryPhrase ||
        strongMemoryHits > 0 ||
        (softMemoryHits > 0 && !sig.asksCodeTrace);

    // Require genuine historical phrasing rather than single colliding domain nouns.
    const bool explicitHistoricalPhrase =
        lower.find("historical") != std::string::npos ||
        lower.find("archival") != std::string::npos ||
        lower.find("chronology") != std::string::npos ||
        lower.find("previous session") != std::string::npos ||
        lower.find("audit trail") != std::string::npos ||
        lower.find("earlier version") != std::string::npos ||
        historyHits >= 2;
    sig.asksHistory = explicitHistoricalPhrase;
    return sig;
}

inline bool hasCodeExtension(const std::string& lowerRel) {
    static const char* kExts[] = {
        ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs",
        ".py", ".cpp", ".hpp", ".cc", ".cxx", ".h", ".c",
        ".rs", ".go", ".java", ".cs", ".css", ".scss", ".html", ".sh", ".ps1"
    };
    for (const char* ext : kExts) {
        const size_t len = std::char_traits<char>::length(ext);
        if (lowerRel.size() > len &&
            lowerRel.compare(lowerRel.size() - len, len, ext) == 0) {
            return true;
        }
    }
    return false;
}

// Continuous soft role suitability score in [0.18, 1.18] — NEVER a binary cliff!
inline double continuousRoleSuitability(const std::string& relPath,
                                        const QueryIntentSignals& intent) {
    const std::string lower = lowerEvidenceText(relPath);
    const size_t slash = lower.find_last_of('/');
    const std::string base = (slash == std::string::npos) ? lower : lower.substr(slash + 1);

    // 1. Curated active repository memory (intentionally saved records — never bury behind noise)
    if (lower.rfind(".agents/memory/", 0) == 0) {
        if (base == "project_genesis.md" || base == "core_memory.md") {
            return intent.asksMemory ? 1.24 : (intent.asksHistory ? 0.92 : (intent.asksCodeTrace ? 0.78 : 0.94));
        }
        if (base == "episodic_memory.md") {
            return intent.asksHistory ? 1.18 : (intent.asksMemory ? 0.96 : (intent.asksCodeTrace ? 0.62 : 0.72));
        }
        if (base == "archival_memory.md") {
            return intent.asksHistory ? 1.18 : 0.60;
        }
        return intent.asksMemory ? 0.92 : 0.66;
    }

    // 1b. Managed working diagnostics & imported skill examples (never outrank product code/docs)
    if (lower.rfind(".agents/working/", 0) == 0 ||
        lower.rfind(".agents/skills/", 0) == 0 ||
        lower.find("/.agents/working/") != std::string::npos ||
        lower.find("/.agents/skills/") != std::string::npos) {
        return 0.22;
    }

    // 2. Archived docs, plans, drafts & transcripts (domain-general paths only)
    if (lower.find("/transcripts/") != std::string::npos) {
        return intent.asksHistory ? 0.88 : 0.20;
    }
    if (lower.find("docs/research/") != std::string::npos ||
        lower.find("docs/archive/") != std::string::npos ||
        lower.find("docs/plans/") != std::string::npos ||
        lower.rfind("drafts/", 0) == 0 ||
        lower.find("/drafts/") != std::string::npos) {
        return intent.asksHistory ? 0.85 : 0.24;
    }

    // 2b. Non-code OS launcher / asset / lock files must never crowd out source code.
    {
        static const char* kAssetExts[] = {
            ".desktop", ".lnk", ".ico", ".svg", ".lock", ".log"
        };
        for (const char* ext : kAssetExts) {
            const size_t len = std::char_traits<char>::length(ext);
            if (lower.size() > len &&
                lower.compare(lower.size() - len, len, ext) == 0) {
                return 0.15;
            }
        }
    }

    // 3. Large lockfiles & evaluation fixtures
    if (lower.size() > 5 && lower.compare(lower.size() - 5, 5, ".json") == 0) {
        if (lower.find("evaluation/") != std::string::npos ||
            base == "package-lock.json") {
            return intent.asksDocsOrLedger ? 0.78 : 0.20;
        }
        return intent.asksDocsOrLedger ? 0.80 : 0.48;
    }

    // 4. Test & spec suites
    const bool isTest =
        lower.rfind("tests/", 0) == 0 ||
        lower.find("/tests/") != std::string::npos ||
        lower.find("/test/") != std::string::npos ||
        base.rfind("test_", 0) == 0 ||
        base.find(".test.") != std::string::npos ||
        base.find(".spec.") != std::string::npos;
    if (isTest) {
        return intent.asksTests ? 1.00 : 0.50;
    }

    // 5. Executable source code (including scripts/ and tools/*/src/)
    if (hasCodeExtension(lower)) {
        if (lower.find("/vendor/") != std::string::npos ||
            lower.rfind("vendor/", 0) == 0) {
            return 0.32;
        }
        if (base.find("scratch") != std::string::npos ||
            lower.find("/fixtures/") != std::string::npos) {
            return 0.50;
        }
        return intent.asksHistory ? 0.68 : 1.00;
    }

    // 6. Other docs / dated handoffs / audits vs clean product documentation
    if (lower.rfind("docs/", 0) == 0 ||
        lower.find("handoff") != std::string::npos ||
        lower.find("audit") != std::string::npos ||
        lower.find("chronology") != std::string::npos ||
        lower.find("census") != std::string::npos ||
        lower.find("roadmap") != std::string::npos ||
        lower.find("recovery_ledger") != std::string::npos) {
        const bool isHistoricalDoc =
            lower.find("handoff") != std::string::npos ||
            lower.find("audit") != std::string::npos ||
            lower.find("chronology") != std::string::npos ||
            lower.find("census") != std::string::npos ||
            lower.find("roadmap") != std::string::npos ||
            lower.find("recovery_ledger") != std::string::npos;
        if (isHistoricalDoc) {
            return (intent.asksHistory || intent.asksDocsOrLedger) ? 0.88 : 0.26;
        }
        // Clean product documentation (e.g., docs/REFUND_POLICY.md) wins on policy/spec
        // queries, while yielding softly to executable code on code-trace queries.
        return intent.asksCodeTrace ? 0.62 : 1.00;
    }

    // 7. Root documentation (AGENTS.md, README.md)
    if (base == "agents.md" || base == "readme.md") {
        return intent.asksMemory ? 0.94 : 0.78;
    }

    return 0.72;
}

// Helper: split a filename stem (without extension) into meaningful identity tokens.
inline std::vector<std::string> extractBaseStemTokens(std::string_view relPath) {
    const size_t slash = relPath.find_last_of("/\\");
    std::string_view base = (slash == std::string_view::npos) ? relPath : relPath.substr(slash + 1);
    const size_t dot = base.find_last_of('.');
    if (dot != std::string_view::npos && dot > 0) {
        base = base.substr(0, dot);
    }
    const auto raw = tokenize(base);
    std::vector<std::string> out;
    out.reserve(raw.size());
    std::unordered_set<std::string> seen;
    for (const auto& t : raw) {
        if (t.size() >= 2 && seen.insert(t).second) {
            out.push_back(t);
        }
    }
    return out;
}

inline bool tokenStemMatches(std::string_view a, std::string_view b) {
    if (a == b) return true;
    if (a.size() < 4 || b.size() < 4) return false;
    // Shared >=4-char prefix covering singular/plural & verb/noun morphology
    // (e.g. exclusion/exclusions, launch/launcher/launches, typo/typos, resize/resizing).
    const size_t minLen = std::min(a.size(), b.size());
    const size_t maxLen = std::max(a.size(), b.size());
    if (maxLen - minLen <= 4) {
        size_t common = 0;
        while (common < minLen && a[common] == b[common]) ++common;
        if (common >= 5 || (common >= 4 && common + 2 >= minLen)) return true;
    }
    if (a.size() >= 5 && b.size() >= 5 &&
        (a.find(b) != std::string_view::npos || b.find(a) != std::string_view::npos)) {
        return true;
    }
    return false;
}

// Zoekt-style BM25F field signal: IDF-weighted path/filename recall + basename precision + symbol match
inline double computePathAndSymbolMatch(
    const std::string& relPath,
    const Chunk& chunk,
    const QueryIntentSignals& intent,
    const std::vector<std::string>& pathTokens,
    const IndexData& index
) {
    if (intent.highSignalTokens.empty()) return 0.0;

    auto tokenIdfWeight = [&](const std::string& t) -> double {
        const double idfVal = index.findTermIdf(t);
        if (idfVal > 0.0) {
            return std::max(0.65, std::min(5.5, idfVal));
        }
        return (t.size() >= 6) ? 2.6 : 1.8;
    };

    // 1. Basename + path token match (IDF-weighted so rare identifiers dominate generic nouns)
    const auto baseStemTokens = extractBaseStemTokens(relPath);
    std::unordered_set<std::string> baseSet(baseStemTokens.begin(), baseStemTokens.end());
    std::unordered_set<std::string> pathSet(pathTokens.begin(), pathTokens.end());

    double pathHitWeight = 0.0;
    double totalWeight = 0.0;
    for (const auto& qt : intent.highSignalTokens) {
        const double tw = tokenIdfWeight(qt);
        totalWeight += tw;
        if (baseSet.count(qt)) {
            pathHitWeight += tw * 1.0;
        } else if (pathSet.count(qt)) {
            pathHitWeight += tw * 0.55;
        } else if (qt.size() >= 4) {
            for (const auto& bt : baseStemTokens) {
                if (tokenStemMatches(bt, qt)) {
                    pathHitWeight += tw * 0.72;
                    break;
                }
            }
        }
    }
    const double queryPathRecall =
        (totalWeight > 0.0) ? std::min(1.0, pathHitWeight / (totalWeight * 0.45)) : 0.0;

    // 1b. IDF-weighted Zoekt basename precision: distinctive file identities (e.g. cold_archive,
    // index_exclusions, phantom-handoff, token-economizer) score high without letting generic
    // repo-wide words (e.g. antigravity, hook) override stronger body BM25 hits.
    double basePrecision = 0.0;
    if (!baseStemTokens.empty()) {
        double matchedBaseW = 0.0;
        double totalBaseW = 0.0;
        size_t exactHits = 0;
        size_t distinctiveHits = 0;
        for (const auto& bt : baseStemTokens) {
            const double bw = tokenIdfWeight(bt);
            totalBaseW += bw;
            if (intent.tokenSet.count(bt)) {
                matchedBaseW += bw;
                ++exactHits;
                if (bw >= 2.2) ++distinctiveHits;
            } else {
                for (const auto& qt : intent.highSignalTokens) {
                    if (tokenStemMatches(bt, qt)) {
                        matchedBaseW += bw * 0.75;
                        if (std::max(bw, tokenIdfWeight(qt)) >= 2.2) ++distinctiveHits;
                        break;
                    }
                }
            }
        }
        const double ratio = (totalBaseW > 0.0) ? std::min(1.0, matchedBaseW / totalBaseW) : 0.0;
        if (distinctiveHits >= 2 || (exactHits >= 1 && distinctiveHits >= 1 && baseStemTokens.size() <= 3)) {
            basePrecision = ratio;
        } else if (distinctiveHits >= 1) {
            basePrecision = std::min(0.60, 0.65 * ratio);
        } else if (exactHits >= 2) {
            basePrecision = std::min(0.45, 0.50 * ratio);
        }
    }
    const double pathScore = std::min(
        1.0, std::max(queryPathRecall, 0.55 * queryPathRecall + 0.45 * basePrecision)
    );

    // 2. Symbol declaration / markdown heading line match (zero-allocation string_view scan)
    const bool isMarkdown = relPath.size() > 3 &&
        lowerEvidenceText(relPath.substr(relPath.size() - 3)) == ".md";
    const std::string_view text = chunk.text();
    size_t pos = 0;
    size_t scanned = 0;
    size_t declCount = 0;
    size_t matchedDeclHits = 0;
    while (pos < text.size() && scanned < 140) {
        const size_t nl = text.find('\n', pos);
        const size_t end = (nl == std::string_view::npos) ? text.size() : nl;
        std::string_view line = text.substr(pos, end - pos);
        pos = (nl == std::string_view::npos) ? text.size() : nl + 1;
        ++scanned;

        const size_t first = line.find_first_not_of(" \t\r");
        if (first == std::string_view::npos) continue;
        const std::string_view trimmed = line.substr(first);
        const bool isMdHeading = isMarkdown && (
            trimmed.rfind("# ", 0) == 0 ||
            trimmed.rfind("## ", 0) == 0 ||
            trimmed.rfind("### ", 0) == 0
        );
        const bool isDecl =
            isMdHeading ||
            trimmed.rfind("def ", 0) == 0 || trimmed.rfind("async def ", 0) == 0 ||
            trimmed.rfind("class ", 0) == 0 || trimmed.rfind("export ", 0) == 0 ||
            trimmed.rfind("function ", 0) == 0 || trimmed.rfind("async function ", 0) == 0 ||
            trimmed.rfind("struct ", 0) == 0 || trimmed.rfind("interface ", 0) == 0 ||
            trimmed.rfind("type ", 0) == 0 || trimmed.rfind("inline ", 0) == 0 ||
            trimmed.rfind("fn ", 0) == 0 || trimmed.rfind("const ", 0) == 0 ||
            (trimmed.size() > 2 && trimmed[0] == '.' && std::isalpha(static_cast<unsigned char>(trimmed[1])));
        if (!isDecl) continue;
        ++declCount;
        const auto lineTokens = tokenize(trimmed.substr(0, std::min<size_t>(trimmed.size(), 160)));
        size_t lineMatchCount = 0;
        for (const auto& lt : lineTokens) {
            if (intent.tokenSet.count(lt)) {
                ++lineMatchCount;
            }
        }
        if (lineMatchCount > 0) {
            matchedDeclHits += std::min<size_t>(lineMatchCount, 3);
        }
    }
    const double symMatch = matchedDeclHits > 0
        ? std::min(1.0, std::log1p(static_cast<double>(matchedDeclHits)) / std::log1p(4.0))
        : (declCount > 0 ? 0.12 * std::min(1.0, std::log1p(static_cast<double>(declCount)) / 2.5) : 0.0);

    return std::min(1.0, 0.68 * pathScore + 0.32 * symMatch);
}

struct ScoredCandidateMeta {
    std::string relPath;
    std::array<double, kFeatureDim> features{};
    anisguard_flyhash::FlyCode flyCode;
    double pprScore = 0.0;
    uint32_t coveredMask = 0U;
};

inline anisguard_flyhash::FlyCode computeChunkFlyCode(
    const Chunk& chunk,
    const IndexData& index
) {
    const std::string_view hint = anisguard_flyhash::compactPathHint(chunk.filePath);
    auto idfFn = [&](const std::string& tok) -> double { return index.findTermIdf(tok); };
    if (!chunk.snapshotText && !chunk.mmapContentPtr && !chunk.tokens.empty()) {
        return anisguard_flyhash::encodeTokensAndTrigramsWithLookup(chunk.tokens, idfFn, hint, 140);
    }
    if (!chunk.snapshotText && !chunk.mmapContentPtr && chunk.tokenCount() > 0) {
        const size_t n = std::min<size_t>(chunk.tokenCount(), 140);
        std::vector<std::string> toks;
        toks.reserve(n);
        for (size_t i = 0; i < n; ++i) toks.push_back(chunk.tokenAt(i));
        return anisguard_flyhash::encodeTokensAndTrigramsWithLookup(toks, idfFn, hint, 140);
    }
    const auto toks = tokenize(chunk.text().substr(0, std::min<size_t>(chunk.text().size(), 2800)));
    return anisguard_flyhash::encodeTokensAndTrigramsWithLookup(toks, idfFn, hint, 140);
}

inline void ensureV3FlyCache(const IndexData& index) {
    const size_t n = index.chunks.size();
    auto& cache = index.v3Cache;
    if (index.mmapView && index.mmapView->hasFlyCodes() && index.mmapView->numChunks() <= n) {
        const size_t baseN = index.mmapView->numChunks();
        const size_t overlayN = n - baseN;
        if (overlayN == 0) {
            cache.overlayFlyCodes.clear();
            cache.flyGeneration = index.hotOverlayGeneration;
            return; // Zero-copy FlyHash codes mapped directly from disk!
        }
        if (cache.flyGeneration != index.hotOverlayGeneration || cache.overlayFlyCodes.size() != overlayN) {
            cache.overlayFlyCodes.resize(overlayN);
            for (size_t i = 0; i < overlayN; ++i) {
                const Chunk& ch = index.chunks[baseN + i];
                cache.overlayFlyCodes[i] = ch.superseded
                    ? anisguard_flyhash::FlyCode{}
                    : computeChunkFlyCode(ch, index);
            }
            cache.flyGeneration = index.hotOverlayGeneration;
        }
        return;
    }
    if (!cache.flyReady || cache.flyChunkCount != n || cache.flyCodes.size() != n ||
        cache.flyGeneration != index.hotOverlayGeneration) {
        cache.flyCodes.resize(n);
        for (size_t i = 0; i < n; ++i) {
            cache.flyCodes[i] = index.chunks[i].superseded
                ? anisguard_flyhash::FlyCode{}
                : computeChunkFlyCode(index.chunks[i], index);
        }
        cache.flyChunkCount = n;
        cache.flyGeneration = index.hotOverlayGeneration;
        cache.flyReady = true;
    }
}

inline anisguard_sem::QuantizedVec encodeChunkForSemantic(
    const Chunk& chunk,
    const anisguard_sem::StaticEmbeddingModel& model
) {
    const std::string_view hint = anisguard_flyhash::compactPathHint(chunk.filePath);
    const std::string_view body = chunk.text();
    const size_t bodyLen = std::min<size_t>(body.size(), 1800);
    std::string combined;
    combined.reserve(hint.size() + 1 + bodyLen);
    combined.append(hint.data(), hint.size());
    combined.push_back(' ');
    combined.append(body.data(), bodyLen);
    return model.encodeText(combined, 1900, 140);
}

inline void ensureV3SemanticOverlay(
    const IndexData& index,
    const anisguard_sem::StaticEmbeddingModel& model
) {
    if (!index.semView || !index.semView->valid()) return;
    const size_t baseN = static_cast<size_t>(index.semView->numChunks());
    const size_t n = index.chunks.size();
    auto& cache = index.v3Cache;
    if (baseN >= n) {
        cache.overlaySemVecs.clear();
        cache.semGeneration = index.hotOverlayGeneration;
        return;
    }
    const size_t overlayN = n - baseN;
    if (cache.semGeneration != index.hotOverlayGeneration ||
        cache.overlaySemVecs.size() != overlayN) {
        cache.overlaySemVecs.resize(overlayN);
        for (size_t i = 0; i < overlayN; ++i) {
            const Chunk& ch = index.chunks[baseN + i];
            cache.overlaySemVecs[i] = ch.superseded
                ? anisguard_sem::QuantizedVec{}
                : encodeChunkForSemantic(ch, model);
        }
        cache.semGeneration = index.hotOverlayGeneration;
    }
}

inline void ensureV3FileCache(const IndexData& index) {
    const size_t n = index.chunks.size();
    auto& cache = index.v3Cache;
    if (!cache.filesReady || cache.filesChunkCount != n ||
        cache.filesGeneration != index.hotOverlayGeneration) {
        cache.uniqueFiles.clear();
        if (index.mmapView && index.mmapView->valid() && index.mmapView->numChunks() == n &&
            index.hotOverlayGeneration == 0) {
            const auto& mv = *index.mmapView;
            const uint32_t nf = mv.numUniqueFiles();
            cache.uniqueFiles.reserve(nf);
            for (uint32_t fi = 0; fi < nf; ++fi) {
                V3FileIndexEntry entry;
                entry.filePath = std::string(mv.filePathText(fi));
                entry.baseStemTokens = extractBaseStemTokens(entry.filePath);
                cache.uniqueFiles.push_back(std::move(entry));
            }
            for (uint32_t docId = 0; docId < n; ++docId) {
                if (index.chunks[docId].superseded) continue;
                const uint32_t fi = mv.chunkRec(docId).fileId;
                if (fi < cache.uniqueFiles.size()) {
                    cache.uniqueFiles[fi].docIds.push_back(docId);
                }
            }
            cache.filesChunkCount = n;
            cache.filesGeneration = index.hotOverlayGeneration;
            cache.filesReady = true;
            return;
        }
        std::unordered_map<std::string, size_t> seenIdx;
        seenIdx.reserve(n / 4 + 32);
        for (size_t docId = 0; docId < n; ++docId) {
            if (index.chunks[docId].superseded) continue;
            const std::string& fp = index.chunks[docId].filePath;
            auto it = seenIdx.find(fp);
            if (it == seenIdx.end()) {
                const size_t idx = cache.uniqueFiles.size();
                seenIdx.emplace(fp, idx);
                V3FileIndexEntry entry;
                entry.filePath = fp;
                entry.baseStemTokens = extractBaseStemTokens(fp);
                entry.docIds.push_back(docId);
                cache.uniqueFiles.push_back(std::move(entry));
            } else {
                cache.uniqueFiles[it->second].docIds.push_back(docId);
            }
        }
        cache.filesChunkCount = n;
        cache.filesGeneration = index.hotOverlayGeneration;
        cache.filesReady = true;
    }
}

inline void persistRankFeatureTelemetry(
    const fs::path& repositoryRoot,
    const std::vector<RankedEvidence>& ranked,
    const std::vector<ScoredCandidateMeta>& metas,
    const std::string& queryText,
    bool readOnlyGuard = false,
    const anisguard_circuit::TierPosteriors* precomputedTierCircuit = nullptr
) {
    if (readOnlyGuard) return;
    if (repositoryRoot.empty() || ranked.empty() || metas.size() != ranked.size()) return;
    if (!envFlagEnabled("ANISGUARD_WRITE_RANK_TELEMETRY", true)) return;
    if (envFlagTruthy("ANISGUARD_OBSERVER_MODE")) return;
    if (envFlagTruthy("ANISGUARD_CONNECTED_SCOPE_READ_ONLY")) return;
    if (const char* helaEnv = std::getenv("ANISGUARD_HELA_MODE")) {
        if (trimLowerEnv(helaEnv) != "learn") return;
    }

    std::error_code ec;
    const fs::path agentsDir = repositoryRoot / ".agents";
    if (isUnifiedLearningSymlink(agentsDir)) {
        std::cerr << "[AnisGuard] rank telemetry refused: .agents is a symlink\n";
        return;
    }
    const fs::file_status agentsSt = fs::symlink_status(agentsDir, ec);
    if (ec) return;
    if (fs::is_symlink(agentsSt)) {
        std::cerr << "[AnisGuard] rank telemetry refused: .agents is a symlink\n";
        return;
    }
    if (!fs::is_directory(agentsSt)) return;
    const fs::path workingDir = agentsDir / "working";
    if (isUnifiedLearningSymlink(workingDir)) {
        std::cerr << "[AnisGuard] rank telemetry refused: .agents/working is a symlink\n";
        return;
    }
    const fs::file_status workingSt = fs::symlink_status(workingDir, ec);
    if (ec) return;
    if (fs::is_symlink(workingSt)) {
        std::cerr << "[AnisGuard] rank telemetry refused: .agents/working is a symlink\n";
        return;
    }
    if (!fs::is_directory(workingSt)) return;

    auto safeNum = [](double v) -> double {
        return std::isfinite(v) ? v : 0.0;
    };

    try {
        std::ostringstream out;
        out << "{\"schema_version\":1,\"query_sha256\":" << jsonQuoted(sha256Hex(queryText))
            << ",\"feature_names\":[\"bm25_norm\",\"path_symbol_norm\",\"query_coverage_norm\","
               "\"ast_ppr_norm\",\"hela_assoc_norm\",\"role_suitability\","
               "\"flyhash_sim_norm\",\"outcome_path_prior\"],\"items\":[";
        std::unordered_set<std::string> emitted;
        size_t count = 0;
        for (size_t i = 0; i < ranked.size() && count < 20; ++i) {
            const std::string& rel = metas[i].relPath;
            if (rel.empty() || !emitted.insert(rel).second) continue;
            if (count > 0) out << ",";
            out << "{\"path\":" << jsonQuoted(rel)
                << ",\"score\":" << std::fixed << std::setprecision(4) << safeNum(ranked[i].score)
                << ",\"features\":[";
            for (size_t k = 0; k < kFeatureDim; ++k) {
                if (k > 0) out << ",";
                out << std::fixed << std::setprecision(4) << safeNum(metas[i].features[k]);
            }
            out << "]}";
            ++count;
        }
        out << "]";
        if (envFlagEnabled("ANISGUARD_V3_TIER_CIRCUIT", true)) {
            const auto tp = precomputedTierCircuit
                ? *precomputedTierCircuit
                : anisguard_circuit::inferTierPosteriors(repositoryRoot, queryText);
            out << ",\"compiled_tier_circuit\":{\"loaded\":" << (tp.loadedFromDisk ? "true" : "false")
                << ",\"observed_rows\":" << tp.observedRows
                << ",\"version\":" << jsonQuoted(tp.version)
                << ",\"intent_gear\":" << jsonQuoted(tp.evidence.intentGear)
                << ",\"probabilities\":{\"need_core\":" << std::fixed << std::setprecision(4) << tp.needCore
                << ",\"need_episodic_playbook\":" << tp.needEpisodicPlaybook
                << ",\"need_archival_cold\":" << tp.needArchivalCold
                << ",\"need_global_tier\":" << tp.needGlobalTier
                << ",\"need_source_ast\":" << tp.needSourceAst << "}}";
        }
        out << "}\n";
#ifndef _WIN32
        struct FdGuard {
            int fd = -1;
            explicit FdGuard(int f = -1) : fd(f) {}
            ~FdGuard() { if (fd >= 0) ::close(fd); }
            FdGuard(const FdGuard&) = delete;
            FdGuard& operator=(const FdGuard&) = delete;
        };
        FdGuard agentsFd(::open(agentsDir.c_str(), O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC));
        if (agentsFd.fd < 0) {
            std::cerr << "[AnisGuard] rank telemetry refused: cannot open .agents directory safely: "
                      << std::strerror(errno) << "\n";
            return;
        }
        FdGuard dirFd(::openat(agentsFd.fd, "working", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC));
        if (dirFd.fd < 0) {
            std::cerr << "[AnisGuard] rank telemetry refused: cannot open .agents/working safely: "
                      << std::strerror(errno) << "\n";
            return;
        }
        constexpr const char* kDestName = "last-rank-features-v1.json";
        struct stat destInfo{};
        if (::fstatat(dirFd.fd, kDestName, &destInfo, AT_SYMLINK_NOFOLLOW) == 0) {
            if (!S_ISREG(destInfo.st_mode)) {
                std::cerr << "[AnisGuard] rank telemetry refused: target is not a regular file\n";
                return;
            }
        } else if (errno != ENOENT) {
            std::cerr << "[AnisGuard] rank telemetry failed: stat target: "
                      << std::strerror(errno) << "\n";
            return;
        }
        const std::string payload = out.str();
        const std::string tmpName = "last-rank-features-v1.json.tmp." +
            std::to_string(static_cast<long long>(::getpid())) + "." +
            std::to_string(std::chrono::steady_clock::now().time_since_epoch().count());
        FdGuard tmpFd(::openat(
            dirFd.fd, tmpName.c_str(),
            O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600
        ));
        if (tmpFd.fd < 0) {
            std::cerr << "[AnisGuard] rank telemetry failed: open temp file: "
                      << std::strerror(errno) << "\n";
            return;
        }
        bool writeOk = true;
        size_t offset = 0;
        while (offset < payload.size()) {
            const ssize_t n = ::write(tmpFd.fd, payload.data() + offset, payload.size() - offset);
            if (n < 0) {
                if (errno == EINTR) continue;
                std::cerr << "[AnisGuard] rank telemetry failed: write temp file: "
                          << std::strerror(errno) << "\n";
                writeOk = false;
                break;
            }
            if (n == 0) {
                std::cerr << "[AnisGuard] rank telemetry failed: zero-byte write on temp file\n";
                writeOk = false;
                break;
            }
            offset += static_cast<size_t>(n);
        }
        // Ephemeral per-query telemetry uses atomic write+close+renameat without
        // blocking the ext4 journal via fsync (durable learning state still fsyncs).
        struct stat openTmpInfo{}, namedTmpInfo{};
        if (writeOk && (::fstat(tmpFd.fd, &openTmpInfo) != 0 ||
                        ::fstatat(dirFd.fd, tmpName.c_str(), &namedTmpInfo, AT_SYMLINK_NOFOLLOW) != 0 ||
                        !S_ISREG(namedTmpInfo.st_mode) ||
                        openTmpInfo.st_dev != namedTmpInfo.st_dev ||
                        openTmpInfo.st_ino != namedTmpInfo.st_ino)) {
            std::cerr << "[AnisGuard] rank telemetry refused: temp file identity changed before rename\n";
            writeOk = false;
        }
        if (::close(tmpFd.fd) != 0 && writeOk) {
            std::cerr << "[AnisGuard] rank telemetry failed: close temp file: "
                      << std::strerror(errno) << "\n";
            writeOk = false;
        }
        tmpFd.fd = -1;
        if (writeOk) {
            if (::fstatat(dirFd.fd, kDestName, &destInfo, AT_SYMLINK_NOFOLLOW) == 0) {
                if (!S_ISREG(destInfo.st_mode)) {
                    std::cerr << "[AnisGuard] rank telemetry refused: target became non-regular before rename\n";
                    writeOk = false;
                }
            } else if (errno != ENOENT) {
                std::cerr << "[AnisGuard] rank telemetry failed: re-stat target: "
                          << std::strerror(errno) << "\n";
                writeOk = false;
            }
        }
        if (!writeOk) {
            ::unlinkat(dirFd.fd, tmpName.c_str(), 0);
            return;
        }
        if (::renameat(dirFd.fd, tmpName.c_str(), dirFd.fd, kDestName) != 0) {
            std::cerr << "[AnisGuard] rank telemetry failed: rename temp file: "
                      << std::strerror(errno) << "\n";
            ::unlinkat(dirFd.fd, tmpName.c_str(), 0);
            return;
        }
#else
        const fs::path dest = workingDir / "last-rank-features-v1.json";
        if (isUnifiedLearningSymlink(dest)) {
            std::cerr << "[AnisGuard] rank telemetry refused: target is a symlink/reparse point\n";
            return;
        }
        const fs::file_status destSt = fs::symlink_status(dest, ec);
        if (!ec && (fs::is_symlink(destSt) || !fs::is_regular_file(destSt))) {
            std::cerr << "[AnisGuard] rank telemetry refused: target is not a regular file\n";
            return;
        }
        static std::atomic<uint64_t> winTmpSeq{0};
        const fs::path tmp = workingDir / ("last-rank-features-v1.json.tmp." +
            std::to_string(static_cast<unsigned long long>(::GetCurrentProcessId())) + "." +
            std::to_string(winTmpSeq.fetch_add(1ULL, std::memory_order_relaxed)) + "." +
            std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
        const std::string payload = out.str();
        HANDLE hTmp = ::CreateFileW(
            tmp.wstring().c_str(),
            GENERIC_WRITE,
            0,
            nullptr,
            CREATE_NEW,
            FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT,
            nullptr
        );
        if (hTmp == INVALID_HANDLE_VALUE) {
            std::cerr << "[AnisGuard] rank telemetry failed: could not create exclusive temp file\n";
            return;
        }
        bool writeOk = true;
        size_t offset = 0;
        while (offset < payload.size()) {
            const DWORD chunk = static_cast<DWORD>(std::min<size_t>(payload.size() - offset, 1024ULL * 1024ULL));
            DWORD did = 0;
            if (!::WriteFile(hTmp, payload.data() + offset, chunk, &did, nullptr) || did == 0) {
                writeOk = false;
                break;
            }
            offset += static_cast<size_t>(did);
        }
        ::CloseHandle(hTmp);
        if (!writeOk || isUnifiedLearningSymlink(dest)) {
            std::cerr << "[AnisGuard] rank telemetry failed: write or target validation error\n";
            fs::remove(tmp, ec);
            return;
        }
        bool moved = false;
        for (int attempt = 0; attempt < 5; ++attempt) {
            if (::MoveFileExW(tmp.wstring().c_str(), dest.wstring().c_str(),
                              MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
                moved = true;
                break;
            }
            const DWORD err = ::GetLastError();
            if (err != ERROR_ACCESS_DENIED && err != ERROR_SHARING_VIOLATION) break;
            ::Sleep(10);
        }
        if (!moved) {
            std::cerr << "[AnisGuard] rank telemetry failed: MoveFileExW error\n";
            fs::remove(tmp, ec);
        }
#endif
    } catch (const std::bad_alloc&) {
        throw;
    } catch (const std::filesystem::filesystem_error& err) {
        std::cerr << "[AnisGuard] rank telemetry filesystem error: " << err.what() << "\n";
    } catch (const std::ios_base::failure& err) {
        std::cerr << "[AnisGuard] rank telemetry io error: " << err.what() << "\n";
    } catch (const std::runtime_error& err) {
        std::cerr << "[AnisGuard] rank telemetry error: " << err.what() << "\n";
    }
}

inline std::vector<ScoredCandidateMeta> applyContinuousV3Ranking(
    std::vector<RankedEvidence>& ranked,
    const IndexData& index,
    const fs::path& repositoryRoot,
    const std::string& queryText,
    const std::string& tier,
    bool globalMemory,
    const std::function<bool(const std::string&)>& allowPath,
    bool enableHeavyFeatures = true,
    bool useLearnedState = true,
    bool* outLowConfidence = nullptr,
    QueryIntentSignals* outIntent = nullptr,
    anisguard_circuit::TierPosteriors* outTierCircuit = nullptr,
    bool* outHasTierCircuit = nullptr,
    const ParsedQueryNegation* precomputedNeg = nullptr
) {
    if (outLowConfidence) *outLowConfidence = false;
    if (outHasTierCircuit) *outHasTierCircuit = false;
    std::vector<ScoredCandidateMeta> metas;
    if (globalMemory) return metas;

    const auto semModel = enableHeavyFeatures ? anisguard_sem::loadGlobalSemanticModel() : nullptr;
    const bool hasSemModel = semModel && semModel->valid();
    const size_t semBaseN = (hasSemModel && index.semView && index.semView->valid() &&
                             index.semView->numChunks() <= index.chunks.size())
        ? static_cast<size_t>(index.semView->numChunks())
        : 0U;
    const bool canRescueEmptyViaSem =
        ranked.empty() && hasSemModel && semBaseN > 0U && (tier == "source" || tier == "all");
    if (ranked.empty() && !canRescueEmptyViaSem) return metas;

    const bool useSoftRank = envFlagEnabled("ANISGUARD_V3_SOFT_RANK", true);
    const bool usePpr = enableHeavyFeatures && envFlagEnabled("ANISGUARD_V3_PPR", true);
    const bool useFlyHash = enableHeavyFeatures && envFlagEnabled("ANISGUARD_V3_FLYHASH", true);
    const bool useFirstStageRecall = enableHeavyFeatures && envFlagEnabled("ANISGUARD_V3_FIRST_STAGE_RECALL", true);
    if (!useSoftRank) {
        if (!ranked.empty()) applyHybridRrfFusion(ranked, index, repositoryRoot);
        return metas;
    }

    const ParsedQueryNegation localNeg = precomputedNeg ? ParsedQueryNegation{} : parseQueryNegation(queryText);
    const ParsedQueryNegation& parsedNeg = precomputedNeg ? *precomputedNeg : localNeg;
    const std::string& effectiveQuery = parsedNeg.positiveText;
    const QueryIntentSignals intent = analyzeQueryIntent(effectiveQuery);
    if (outIntent) *outIntent = intent;
    const anisguard_sem::QuantizedVec querySem = hasSemModel
        ? semModel->encodeText(effectiveQuery, 1200, 120)
        : anisguard_sem::QuantizedVec{};
    const bool semActive = hasSemModel && querySem.valid;
    if (semActive && semBaseN > 0U) {
        ensureV3SemanticOverlay(index, *semModel);
    }
    const PdgdWeights weights = useLearnedState ? loadPdgdWeights(repositoryRoot) : PdgdWeights{};
    const auto pathBoostsPtr = useLearnedState
        ? loadUnifiedPathBoostsShared(repositoryRoot)
        : nullptr;
    static const std::map<std::string, double> kEmptyPathBoosts;
    const auto& pathBoosts = pathBoostsPtr ? *pathBoostsPtr : kEmptyPathBoosts;
    const bool useTierCircuit = useLearnedState && envFlagEnabled("ANISGUARD_V3_TIER_CIRCUIT", true);
    const anisguard_circuit::TierPosteriors tierCircuit = useTierCircuit
        ? anisguard_circuit::inferTierPosteriors(repositoryRoot, effectiveQuery)
        : anisguard_circuit::TierPosteriors{};
    if (outTierCircuit && useTierCircuit) {
        *outTierCircuit = tierCircuit;
        if (outHasTierCircuit) *outHasTierCircuit = true;
    }
    const bool circuitActive = useTierCircuit && tierCircuit.loadedFromDisk && tierCircuit.observedRows > 0;
    std::string rootPrefix;
    if (!repositoryRoot.empty()) {
        rootPrefix = repositoryRoot.generic_string();
        if (!rootPrefix.empty() && rootPrefix.back() != '/') rootPrefix.push_back('/');
    }

    // Compute continuous query symbol/traceback certainty in [0, 0.90] so general-English
    // static semantic embeddings assist paraphrases & episodic recall strongly while yielding
    // cleanly to exact BM25 / path / symbol / AST signals on stack traces and explicit code queries.
    const double querySymbolCert = [&]() -> double {
        if (tier == "episodic" || intent.asksMemory || intent.asksHistory) return 0.0;
        double cert = 0.0;
        const std::string lowQ = lowerEvidenceText(effectiveQuery);
        if (lowQ.find("traceback") != std::string::npos ||
            lowQ.find("file \"") != std::string::npos ||
            lowQ.find("error:") != std::string::npos ||
            lowQ.find("exception") != std::string::npos ||
            effectiveQuery.find("::") != std::string::npos ||
            effectiveQuery.find("->") != std::string::npos) {
            cert += 0.45;
        }
        size_t pathOrExtHits = 0;
        size_t codeIdentHits = 0;
        size_t wordCount = 0;
        size_t p = 0;
        while (p < effectiveQuery.size()) {
            while (p < effectiveQuery.size() && std::isspace(static_cast<unsigned char>(effectiveQuery[p]))) ++p;
            if (p >= effectiveQuery.size()) break;
            const size_t s = p;
            while (p < effectiveQuery.size() && !std::isspace(static_cast<unsigned char>(effectiveQuery[p]))) ++p;
            const std::string_view w(effectiveQuery.data() + s, p - s);
            ++wordCount;
            if (w.find('/') != std::string_view::npos ||
                w.find(".py") != std::string_view::npos ||
                w.find(".cpp") != std::string_view::npos ||
                w.find(".hpp") != std::string_view::npos ||
                w.find(".ts") != std::string_view::npos ||
                w.find(".js") != std::string_view::npos ||
                w.find(".json") != std::string_view::npos ||
                w.find(".md") != std::string_view::npos) {
                ++pathOrExtHits;
            }
            bool hasUnder = (w.find('_') != std::string_view::npos);
            bool hasDotModule = false;
            const size_t dotPos = w.find('.');
            if (dotPos != std::string_view::npos && dotPos > 0 && dotPos + 1 < w.size() &&
                std::isalpha(static_cast<unsigned char>(w[dotPos - 1])) &&
                std::isalpha(static_cast<unsigned char>(w[dotPos + 1]))) {
                hasDotModule = true;
            }
            bool hasCamel = false;
            for (size_t k = 1; k < w.size(); ++k) {
                if (std::islower(static_cast<unsigned char>(w[k - 1])) &&
                    std::isupper(static_cast<unsigned char>(w[k]))) {
                    hasCamel = true;
                    break;
                }
            }
            if (hasUnder || hasCamel || hasDotModule) ++codeIdentHits;
        }
        if (pathOrExtHits > 0) {
            cert += std::min(0.45, 0.25 * static_cast<double>(pathOrExtHits));
        }
        if (codeIdentHits > 0 && wordCount > 0) {
            cert += std::min(0.32, 0.16 * static_cast<double>(codeIdentHits));
        }
        if (effectiveQuery.size() > 1800) {
            cert += 0.15;
        }
        return std::min(0.90, cert);
    }();

    auto circuitRoleMultiplier = [&](const std::string& relPath) -> double {
        if (!circuitActive) return 1.0;
        const std::string lower = lowerEvidenceText(relPath);
        double posterior = 0.5;
        if (lower.rfind(".agents/memory/", 0) == 0) {
            const size_t slash = lower.find_last_of('/');
            const std::string base = (slash == std::string::npos) ? lower : lower.substr(slash + 1);
            if (base == "project_genesis.md" || base == "core_memory.md") {
                posterior = tierCircuit.needCore;
            } else if (base == "episodic_memory.md" || base == "project_patterns.md") {
                posterior = tierCircuit.needEpisodicPlaybook;
            } else if (base == "archival_memory.md" || base == "pattern_archive.md") {
                posterior = tierCircuit.needArchivalCold;
            }
        } else if (hasCodeExtension(lower)) {
            posterior = tierCircuit.needSourceAst;
        } else {
            return 1.0;
        }
        // Bounded smooth modulation in [0.88, 1.12] centered at posterior=0.5
        return std::max(0.88, std::min(1.12, 1.0 + 0.24 * (posterior - 0.5)));
    };

    // 1. Preserve raw BM25 & HeLa scores across ALL candidates before trimming to top-128,
    // so candidates injected by FlyHash, Basename, or AST-PPR recall retain their real BM25 & HeLa!
    std::unordered_map<size_t, double> rawBm25ByDoc;
    std::unordered_map<size_t, double> rawAssocByDoc;
    if (enableHeavyFeatures) {
        rawBm25ByDoc.reserve(ranked.size() * 2 + 16);
        rawAssocByDoc.reserve(ranked.size() * 2 + 16);
        for (const auto& cand : ranked) {
            if (cand.baseScore > 0.0) {
                auto& slot = rawBm25ByDoc[cand.docId];
                if (cand.baseScore > slot) slot = cand.baseScore;
            }
            if (cand.associationScore > 0.0) {
                auto& slot = rawAssocByDoc[cand.docId];
                if (cand.associationScore > slot) slot = cand.associationScore;
            }
        }
    }

    // Bound raw BM25 candidate pool to top K=128 FIRST so recall-injected FlyHash,
    // Basename, and AST-PPR candidates are never evicted before continuous scoring!
    auto finiteScore = [](double v) -> double {
        return std::isfinite(v) ? v : -1e300;
    };
    constexpr size_t kMaxBm25Pool = 128;
    if (ranked.size() > kMaxBm25Pool) {
        std::nth_element(
            ranked.begin(),
            ranked.begin() + static_cast<std::ptrdiff_t>(kMaxBm25Pool),
            ranked.end(),
            [&](const RankedEvidence& a, const RankedEvidence& b) {
                const bool ap = a.selectionPriority >= 3 || a.requiredCorrection;
                const bool bp = b.selectionPriority >= 3 || b.requiredCorrection;
                if (ap != bp) return ap > bp;
                const double sa = finiteScore(a.score + a.associationScore);
                const double sb = finiteScore(b.score + b.associationScore);
                if (sa != sb) return sa > sb;
                return a.docId < b.docId;
            }
        );
        ranked.resize(kMaxBm25Pool);
    }

    // 2. Precompute query token bitmask, IDF weights (with OOV weight for abstention),
    // and optional 1024-bit FlyHash once
    const size_t nTokens = std::min<size_t>(intent.highSignalTokens.size(), 32);
    std::unordered_map<std::string, uint32_t> tokenBit;
    tokenBit.reserve(nTokens * 2 + 4);
    std::array<double, 32> tokenIdfWeight{};
    double totalIdfWeight = 0.0;
    const double totalCorpusDocs = static_cast<double>(std::max<size_t>(2, index.chunks.size()));
    const double oovIdfWeight = std::max(1.5, std::log1p(totalCorpusDocs));
    for (size_t t = 0; t < nTokens; ++t) {
        const std::string& tok = intent.highSignalTokens[t];
        tokenBit.emplace(tok, 1U << t);
        const size_t df = index.hasMappedTerms()
            ? index.findTermDf(tok)
            : (index.invertedIndex.count(tok) ? index.invertedIndex.at(tok).size() : 0U);
        const double rawIdf = (df > 0U) ? index.findTermIdf(tok) : 0.0;
        const double w = (df > 0U && rawIdf > 0.0) ? std::max(0.25, rawIdf) : oovIdfWeight;
        tokenIdfWeight[t] = w;
        totalIdfWeight += w;
    }

    anisguard_flyhash::FlyCode queryFly;
    if (useFlyHash && !intent.highSignalTokens.empty()) {
        queryFly = anisguard_flyhash::encodeTokensAndTrigramsWithLookup(
            intent.highSignalTokens,
            [&](const std::string& tok) -> double { return index.findTermIdf(tok); },
            std::string_view(),
            64
        );
    }

    if (useFlyHash) {
        ensureV3FlyCache(index);
    }
    if (useFirstStageRecall || usePpr) {
        ensureV3FileCache(index);
    }

    const size_t mappedBaseN = (index.mmapView && index.mmapView->hasFlyCodes() &&
                                index.mmapView->numChunks() <= index.chunks.size())
        ? static_cast<size_t>(index.mmapView->numChunks())
        : 0U;
    const bool hasMappedFly = mappedBaseN > 0U;
    const bool hasFlyAvailable = hasMappedFly ||
        (index.v3Cache.flyReady && index.v3Cache.flyCodes.size() == index.chunks.size());
    auto flySimDoc = [&](size_t docId) -> double {
        if (hasMappedFly) {
            if (docId < mappedBaseN) {
                return index.mmapView->flySimilarityToDoc(queryFly, static_cast<uint32_t>(docId));
            }
            const size_t ovIdx = docId - mappedBaseN;
            if (ovIdx < index.v3Cache.overlayFlyCodes.size()) {
                return anisguard_flyhash::flySimilarity(queryFly, index.v3Cache.overlayFlyCodes[ovIdx]);
            }
            return 0.0;
        }
        if (index.v3Cache.flyReady && docId < index.v3Cache.flyCodes.size()) {
            return anisguard_flyhash::flySimilarity(queryFly, index.v3Cache.flyCodes[docId]);
        }
        return 0.0;
    };
    auto copyFlyDoc = [&](size_t docId) -> anisguard_flyhash::FlyCode {
        if (hasMappedFly) {
            if (docId < mappedBaseN) {
                return index.mmapView->copyFlyCode(static_cast<uint32_t>(docId));
            }
            const size_t ovIdx = docId - mappedBaseN;
            if (ovIdx < index.v3Cache.overlayFlyCodes.size()) {
                return index.v3Cache.overlayFlyCodes[ovIdx];
            }
            return anisguard_flyhash::FlyCode{};
        }
        if (index.v3Cache.flyReady && docId < index.v3Cache.flyCodes.size()) {
            return index.v3Cache.flyCodes[docId];
        }
        return anisguard_flyhash::FlyCode{};
    };

    std::unordered_set<std::string> presentPaths;
    std::unordered_set<size_t> presentDocIds;
    presentDocIds.reserve(ranked.size() * 2 + 64);
    for (const auto& cand : ranked) {
        presentDocIds.insert(cand.docId);
    }
    if (enableHeavyFeatures && (tier == "all" || tier == "source")) {
        presentPaths.reserve(ranked.size() * 2 + 64);
        for (const auto& cand : ranked) {
            if (cand.docId < index.chunks.size()) {
                presentPaths.insert(relativeRepoPath(index.chunks[cand.docId].filePath, repositoryRoot, rootPrefix));
            }
        }
    }
    const std::string fallbackQid = ranked.empty() ? std::string() : ranked.front().questionId;

    auto semCosDoc = [&](size_t docId) -> double {
        if (!semActive || docId >= index.chunks.size() || index.chunks[docId].superseded) return 0.0;
        if (semBaseN > 0U) {
            if (docId < semBaseN) {
                return static_cast<double>(index.semView->scoreChunk(static_cast<uint32_t>(docId), querySem));
            }
            const size_t ovIdx = docId - semBaseN;
            if (ovIdx < index.v3Cache.overlaySemVecs.size()) {
                return static_cast<double>(
                    anisguard_sem::StaticEmbeddingModel::cosineSimilarity(
                        querySem, index.v3Cache.overlaySemVecs[ovIdx]
                    )
                );
            }
            return 0.0;
        }
        // Zero-write on-the-fly fallback when .agsem sidecar is not built on disk yet.
        const auto cv = encodeChunkForSemantic(index.chunks[docId], *semModel);
        return static_cast<double>(
            anisguard_sem::StaticEmbeddingModel::cosineSimilarity(querySem, cv)
        );
    };

    // 2b-zero: First-stage full-corpus static semantic recall via AGSEM01 (~0.3-6 ms).
    // High-precision rescue for zero-lexical-overlap paraphrases (cos >= 0.40 on code, >= 0.32 on episodic).
    // On symbol/traceback-certain code queries with existing lexical hits, do not inject prose noise.
    if (useFirstStageRecall && semActive && semBaseN > 0U &&
        !intent.asksHistory && !intent.asksMemory &&
        (tier == "all" || tier == "source" || tier == "episodic") &&
        !(querySymbolCert >= 0.55 && !ranked.empty())) {
        const bool episodicTier = (tier == "episodic");
        const double semFloor = ranked.empty()
            ? 0.34
            : (episodicTier ? 0.32 : (0.40 + 0.16 * querySymbolCert));
        std::vector<std::tuple<double, size_t, std::string>> semRecalls;
        std::unordered_map<std::string, std::tuple<double, size_t, double>> bestSemByRel;
        if (!episodicTier) bestSemByRel.reserve(32);
        for (size_t docId = 0; docId < index.chunks.size(); ++docId) {
            if (index.chunks[docId].superseded) continue;
            const double cos = semCosDoc(docId);
            if (cos < semFloor) continue;
            const Chunk& ch = index.chunks[docId];
            if (episodicTier) {
                if (presentDocIds.count(docId)) continue;
                if (!chunkMatchesMemoryTier(ch, tier, false, repositoryRoot) || !allowPath(ch.filePath)) continue;
                semRecalls.emplace_back(cos, docId, std::string());
            } else {
                const std::string rel = relativeRepoPath(ch.filePath, repositoryRoot, rootPrefix);
                if (presentPaths.count(rel)) continue;
                if (!parsedNeg.negatedTargets.empty() && matchesNegatedTarget(rel, parsedNeg.negatedTargets)) continue;
                auto it = bestSemByRel.find(rel);
                if (it == bestSemByRel.end()) {
                    if (isRepositoryMemoryPath(ch.filePath, repositoryRoot)) continue;
                    if (!chunkMatchesMemoryTier(ch, tier, false, repositoryRoot) || !allowPath(ch.filePath)) continue;
                    const double suit = continuousRoleSuitability(rel, intent);
                    if (suit < 0.70) continue;
                    bestSemByRel.emplace(rel, std::make_tuple(cos * (0.60 + 0.40 * suit), docId, suit));
                } else {
                    const double suit = std::get<2>(it->second);
                    const double weighted = cos * (0.60 + 0.40 * suit);
                    if (weighted > std::get<0>(it->second)) {
                        it->second = std::make_tuple(weighted, docId, suit);
                    }
                }
            }
        }
        if (!episodicTier) {
            semRecalls.reserve(bestSemByRel.size());
            for (auto& kv : bestSemByRel) {
                semRecalls.emplace_back(std::get<0>(kv.second), std::get<1>(kv.second), kv.first);
            }
        }
        if (!semRecalls.empty()) {
            std::sort(semRecalls.begin(), semRecalls.end(),
                      [&](const auto& a, const auto& b) {
                          const double sa = finiteScore(std::get<0>(a));
                          const double sb = finiteScore(std::get<0>(b));
                          if (sa != sb) return sa > sb;
                          return std::get<1>(a) < std::get<1>(b);
                      });
            const size_t maxInject = std::min<size_t>(semRecalls.size(), episodicTier ? 12U : 6U);
            for (size_t j = 0; j < maxInject; ++j) {
                const size_t dId = std::get<1>(semRecalls[j]);
                if (!presentDocIds.insert(dId).second) continue;
                const auto bmIt = rawBm25ByDoc.find(dId);
                const double preservedBm25 = (bmIt != rawBm25ByDoc.end()) ? bmIt->second : 0.0;
                const auto assocIt = rawAssocByDoc.find(dId);
                const double preservedAssoc = (assocIt != rawAssocByDoc.end()) ? assocIt->second : 0.0;
                RankedEvidence injected;
                injected.docId = dId;
                injected.score = std::max(0.01, preservedBm25);
                injected.baseScore = preservedBm25;
                injected.associationScore = preservedAssoc;
                injected.selectionPriority = 1;
                injected.questionId = fallbackQid;
                if (!fallbackQid.empty()) injected.questionIds.insert(fallbackQid);
                if (!episodicTier) presentPaths.insert(std::get<2>(semRecalls[j]));
                ranked.push_back(std::move(injected));
            }
        }
    }
    if (ranked.empty()) return metas;

    // 2b. First-stage full-corpus 1024-bit FlyHash + Basename recall pass (~0.8 ms)
    // Pulls pure paraphrase and morphological misses (e.g. typos->fuzzy_fallback,
    // exclusions->index_exclusions, compress tokens->token-economizer) into the
    // candidate pool even when exact BM25 ranked them outside top-128.
    if (useFirstStageRecall && (tier == "all" || tier == "source") && !intent.highSignalTokens.empty()) {
        const auto& cache = index.v3Cache;
        // 2b-i: Full-corpus FlyHash O(N) scan is opt-in (ANISGUARD_V3_FLYHASH_SCAN=1);
        // empirical ablations across SWE-bench_Lite & CoSQA show character-trigram full-corpus
        // injection hurts MRR/R@1/latency, so FlyHash stays focused on bundle dedup & cold-archive.
        const bool useFlyFullScan = useFlyHash && envFlagTruthy("ANISGUARD_V3_FLYHASH_SCAN");
        if (useFlyFullScan && hasFlyAvailable && !queryFly.empty) {
            std::unordered_map<std::string, std::tuple<double, size_t, double>> bestFlyByRel;
            bestFlyByRel.reserve(64);
            constexpr double kFlyRecallFloor = 0.165; // >3.5x random 4.7% floor
            for (size_t docId = 0; docId < index.chunks.size(); ++docId) {
                if (index.chunks[docId].superseded) continue;
                const double sim = flySimDoc(docId);
                if (sim < kFlyRecallFloor) continue;
                const Chunk& ch = index.chunks[docId];
                const std::string rel = relativeRepoPath(ch.filePath, repositoryRoot, rootPrefix);
                if (presentPaths.count(rel)) continue;
                auto it = bestFlyByRel.find(rel);
                if (it == bestFlyByRel.end()) {
                    // Never bypass gem-core's curated-memory lifecycle/supersedes/contradiction filter
                    if (isRepositoryMemoryPath(ch.filePath, repositoryRoot)) continue;
                    if (!chunkMatchesMemoryTier(ch, tier, false, repositoryRoot) || !allowPath(ch.filePath)) continue;
                    const double suit = continuousRoleSuitability(rel, intent);
                    if (suit < 0.35 && !intent.asksHistory) continue;
                    bestFlyByRel.emplace(rel, std::make_tuple(sim * (0.5 + 0.5 * suit), docId, suit));
                } else {
                    const double suit = std::get<2>(it->second);
                    const double weighted = sim * (0.5 + 0.5 * suit);
                    if (weighted > std::get<0>(it->second)) {
                        it->second = std::make_tuple(weighted, docId, suit);
                    }
                }
            }
            if (!bestFlyByRel.empty()) {
                std::vector<std::tuple<double, size_t, std::string>> flyRecalls;
                flyRecalls.reserve(bestFlyByRel.size());
                for (auto& kv : bestFlyByRel) {
                    flyRecalls.emplace_back(std::get<0>(kv.second), std::get<1>(kv.second), kv.first);
                }
                std::sort(flyRecalls.begin(), flyRecalls.end(),
                          [&](const auto& a, const auto& b) {
                              const double sa = finiteScore(std::get<0>(a));
                              const double sb = finiteScore(std::get<0>(b));
                              if (sa != sb) return sa > sb;
                              return std::get<1>(a) < std::get<1>(b);
                          });
                const size_t maxInject = std::min<size_t>(flyRecalls.size(), 24);
                for (size_t j = 0; j < maxInject; ++j) {
                    const size_t dId = std::get<1>(flyRecalls[j]);
                    const auto bmIt = rawBm25ByDoc.find(dId);
                    const double preservedBm25 = (bmIt != rawBm25ByDoc.end()) ? bmIt->second : 0.0;
                    const auto assocIt = rawAssocByDoc.find(dId);
                    const double preservedAssoc = (assocIt != rawAssocByDoc.end()) ? assocIt->second : 0.0;
                    RankedEvidence injected;
                    injected.docId = dId;
                    injected.score = std::max(0.01, preservedBm25);
                    injected.baseScore = preservedBm25;
                    injected.associationScore = preservedAssoc;
                    injected.selectionPriority = 1;
                    injected.questionId = fallbackQid;
                    if (!fallbackQid.empty()) injected.questionIds.insert(fallbackQid);
                    presentPaths.insert(std::get<2>(flyRecalls[j]));
                    ranked.push_back(std::move(injected));
                }
            }
        }

        // 2b-ii: Fast O(uniqueFiles) basename-identity recall pass (~0.1 ms)
        if (cache.filesReady && !cache.uniqueFiles.empty()) {
            std::vector<std::tuple<double, size_t, std::string>> pathRecalls;
            for (const auto& fe : cache.uniqueFiles) {
                if (fe.baseStemTokens.empty() || fe.docIds.empty()) continue;
                size_t exactHits = 0;
                size_t stemHits = 0;
                double hitWeight = 0.0;
                for (const auto& bt : fe.baseStemTokens) {
                    if (bt.size() < 3) continue;
                    if (intent.tokenSet.count(bt)) {
                        ++exactHits;
                        ++stemHits;
                        const double rawIdf = index.findTermIdf(bt);
                        const double idf = (rawIdf > 0.0) ? std::min(6.0, rawIdf) : 2.5;
                        hitWeight += idf;
                    } else {
                        for (const auto& qt : intent.highSignalTokens) {
                            if (tokenStemMatches(bt, qt)) {
                                ++stemHits;
                                const double rawIdf = index.findTermIdf(qt);
                                const double idf = (rawIdf > 0.0) ? std::min(5.5, rawIdf) : 2.2;
                                hitWeight += idf * 0.85;
                                break;
                            }
                        }
                    }
                }
                if (stemHits < 2 && !(exactHits >= 1 && hitWeight >= 3.8)) continue;
                const std::string rel = relativeRepoPath(fe.filePath, repositoryRoot, rootPrefix);
                if (presentPaths.count(rel)) continue;
                const size_t firstId = fe.docIds.front();
                if (firstId >= index.chunks.size()) continue;
                if (isRepositoryMemoryPath(index.chunks[firstId].filePath, repositoryRoot)) continue;
                if (!chunkMatchesMemoryTier(index.chunks[firstId], tier, false, repositoryRoot) ||
                    !allowPath(fe.filePath)) continue;
                const double suit = continuousRoleSuitability(rel, intent);
                if (suit < 0.35 && !intent.asksHistory) continue;
                // Choose the chunk in this file maximizing preserved BM25 + FlyHash similarity
                size_t bestDoc = firstId;
                double bestChunkMetric = -1.0;
                for (size_t d : fe.docIds) {
                    const auto bmIt = rawBm25ByDoc.find(d);
                    const double bm = (bmIt != rawBm25ByDoc.end()) ? bmIt->second : 0.0;
                    const double fs = (useFlyHash && hasFlyAvailable && !queryFly.empty)
                        ? flySimDoc(d)
                        : 0.0;
                    const double metric = bm + 15.0 * fs;
                    if (metric > bestChunkMetric) {
                        bestChunkMetric = metric;
                        bestDoc = d;
                    }
                }
                const double precision = static_cast<double>(stemHits) / static_cast<double>(fe.baseStemTokens.size());
                pathRecalls.emplace_back((hitWeight + 3.0 * precision) * suit, bestDoc, rel);
            }
            if (!pathRecalls.empty()) {
                std::sort(pathRecalls.begin(), pathRecalls.end(),
                          [&](const auto& a, const auto& b) {
                              const double sa = finiteScore(std::get<0>(a));
                              const double sb = finiteScore(std::get<0>(b));
                              if (sa != sb) return sa > sb;
                              return std::get<1>(a) < std::get<1>(b);
                          });
                const size_t maxInject = std::min<size_t>(pathRecalls.size(), 16);
                for (size_t j = 0; j < maxInject; ++j) {
                    const size_t dId = std::get<1>(pathRecalls[j]);
                    const auto bmIt = rawBm25ByDoc.find(dId);
                    const double preservedBm25 = (bmIt != rawBm25ByDoc.end()) ? bmIt->second : 0.0;
                    const auto assocIt = rawAssocByDoc.find(dId);
                    const double preservedAssoc = (assocIt != rawAssocByDoc.end()) ? assocIt->second : 0.0;
                    RankedEvidence injected;
                    injected.docId = dId;
                    injected.score = std::max(0.01, preservedBm25);
                    injected.baseScore = preservedBm25;
                    injected.associationScore = preservedAssoc;
                    injected.selectionPriority = 1;
                    injected.questionId = fallbackQid;
                    if (!fallbackQid.empty()) injected.questionIds.insert(fallbackQid);
                    presentPaths.insert(std::get<2>(pathRecalls[j]));
                    ranked.push_back(std::move(injected));
                }
            }
        }
    }

    // 3. Bidirectional SourceLens AST Personalized PageRank (now AFTER pool trim so neighbors survive!)
    std::unordered_map<std::string, double> pprScores;
    if (usePpr && (tier == "all" || tier == "source")) {
        const auto graphPtr = anisguard_ppr::loadRepoGraphIndex(repositoryRoot);
        const auto& graph = *graphPtr;
        if (graph.loaded) {
            std::unordered_map<std::string, double> seedWeights;
            const size_t seedScan = std::min<size_t>(ranked.size(), 64);
            double maxLex = 0.0;
            for (size_t i = 0; i < seedScan; ++i) {
                maxLex = std::max(maxLex, ranked[i].baseScore);
            }
            if (maxLex > 0.0) {
                for (size_t i = 0; i < seedScan; ++i) {
                    const size_t docId = ranked[i].docId;
                    if (docId >= index.chunks.size() || ranked[i].baseScore <= 0.0) continue;
                    const std::string rel = relativeRepoPath(index.chunks[docId].filePath, repositoryRoot, rootPrefix);
                    if (!graph.pathToId.count(rel)) continue;
                    const double roleW = continuousRoleSuitability(rel, intent);
                    const double w = (ranked[i].baseScore / maxLex) * roleW;
                    auto& slot = seedWeights[rel];
                    if (w > slot) slot = w;
                }
            }
            if (!intent.highSignalTokens.empty()) {
                for (size_t ni = 0; ni < graph.nodes.size(); ++ni) {
                    const std::string& nodeRel = graph.nodes[ni];
                    const auto& btoks = (ni < graph.nodeBaseStemTokens.size())
                        ? graph.nodeBaseStemTokens[ni]
                        : extractBaseStemTokens(nodeRel);
                    size_t hits = 0;
                    for (const auto& bt : btoks) {
                        if (bt.size() >= 3 && intent.tokenSet.count(bt)) {
                            ++hits;
                        } else if (bt.size() >= 4) {
                            for (const auto& qt : intent.highSignalTokens) {
                                if (tokenStemMatches(bt, qt)) {
                                    ++hits;
                                    break;
                                }
                            }
                        }
                    }
                    if (hits > 0) {
                        const double roleW = continuousRoleSuitability(nodeRel, intent);
                        seedWeights[nodeRel] += 0.45 * static_cast<double>(hits) * roleW;
                    }
                }
            }
            pprScores = anisguard_ppr::computePersonalizedPageRank(graph, seedWeights, 0.55, 14);

            // Inject top high-confidence cross-file AST neighbors during final merge pass
            if (enableHeavyFeatures && !pprScores.empty() && !intent.asksMemory && !intent.asksHistory) {
                std::vector<std::pair<double, std::string>> missingNeighbors;
                for (const auto& kv : pprScores) {
                    if (kv.second >= 0.25 && !presentPaths.count(kv.first)) {
                        missingNeighbors.push_back({kv.second, kv.first});
                    }
                }
                std::sort(missingNeighbors.begin(), missingNeighbors.end(),
                          [&](const auto& a, const auto& b) {
                              const double sa = finiteScore(a.first);
                              const double sb = finiteScore(b.first);
                              if (sa != sb) return sa > sb;
                              return a.second < b.second;
                          });
                if (missingNeighbors.size() > 8) missingNeighbors.resize(8);

                if (!missingNeighbors.empty() && index.v3Cache.filesReady) {
                    std::unordered_set<std::string_view> targetRelSet;
                    targetRelSet.reserve(missingNeighbors.size() * 2 + 4);
                    for (const auto& mn : missingNeighbors) targetRelSet.insert(mn.second);
                    std::unordered_map<std::string_view, size_t> firstDocByRel;
                    firstDocByRel.reserve(targetRelSet.size() * 2 + 4);
                    for (const auto& fe : index.v3Cache.uniqueFiles) {
                        if (fe.docIds.empty()) continue;
                        const std::string& fp = fe.filePath;
                        std::string relFallback;
                        std::string_view rel;
                        if (!rootPrefix.empty() && fp.size() > rootPrefix.size() &&
                            fp.compare(0, rootPrefix.size(), rootPrefix) == 0) {
                            rel = std::string_view(
                                fp.data() + rootPrefix.size(), fp.size() - rootPrefix.size()
                            );
                        } else {
                            relFallback = relativeRepoPath(fp, repositoryRoot, rootPrefix);
                            rel = relFallback;
                        }
                        const auto targetIt = targetRelSet.find(rel);
                        if (targetIt == targetRelSet.end() || firstDocByRel.count(*targetIt)) continue;
                        if (isRepositoryMemoryPath(fp, repositoryRoot) || !allowPath(fp)) continue;
                        for (size_t docId : fe.docIds) {
                            if (docId < index.chunks.size() &&
                                chunkMatchesMemoryTier(index.chunks[docId], tier, false, repositoryRoot)) {
                                firstDocByRel.emplace(*targetIt, docId);
                                break;
                            }
                        }
                        if (firstDocByRel.size() == targetRelSet.size()) break;
                    }
                    for (const auto& mn : missingNeighbors) {
                        const auto hit = firstDocByRel.find(mn.second);
                        if (hit == firstDocByRel.end()) continue;
                        const auto bmIt = rawBm25ByDoc.find(hit->second);
                        const double preservedBm25 = (bmIt != rawBm25ByDoc.end()) ? bmIt->second : 0.0;
                        const auto assocIt = rawAssocByDoc.find(hit->second);
                        const double preservedAssoc = (assocIt != rawAssocByDoc.end()) ? assocIt->second : 0.0;
                        RankedEvidence injected;
                        injected.docId = hit->second;
                        injected.score = std::max(0.01, preservedBm25);
                        injected.baseScore = preservedBm25;
                        injected.associationScore = preservedAssoc;
                        injected.selectionPriority = 1;
                        injected.questionId = fallbackQid;
                        if (!fallbackQid.empty()) injected.questionIds.insert(fallbackQid);
                        presentPaths.insert(mn.second);
                        ranked.push_back(std::move(injected));
                    }
                }
            }
        }
    }

    double maxBm25 = 0.0;
    double maxAssoc = 0.0;
    for (const auto& cand : ranked) {
        if (std::isfinite(cand.baseScore) && cand.baseScore > maxBm25) maxBm25 = cand.baseScore;
        if (std::isfinite(cand.associationScore) && cand.associationScore > maxAssoc) maxAssoc = cand.associationScore;
    }

    // Precompute per-query static semantic cosines once across the candidate pool.
    std::vector<double> rawSemByCand;
    if (semActive && !ranked.empty()) {
        rawSemByCand.assign(ranked.size(), 0.0);
        for (size_t i = 0; i < ranked.size(); ++i) {
            rawSemByCand[i] = semCosDoc(ranked[i].docId);
        }
    }

    const double basePprScale = (intent.asksMemory || intent.asksHistory) ? 0.30 : 1.0;
    const double pprIntentScale = circuitActive
        ? basePprScale * std::max(0.85, std::min(1.03, 0.85 + 0.18 * tierCircuit.needSourceAst))
        : basePprScale;

    // Measure pool lexical certainty (top-1 BM25 + BM25 top-1/top-5 sharpness + path/symbol peak)
    // before adding semantic lifts so strong lexical/code hits aren't overridden by English-prose cosine.
    std::vector<double> prePathSym(ranked.size(), 0.0);
    double bestPoolPathSym = 0.0;
    double fifthBm25 = 0.0;
    if (semActive && tier != "episodic" && !ranked.empty()) {
        std::vector<double> bmVals;
        bmVals.reserve(ranked.size());
        for (size_t i = 0; i < ranked.size(); ++i) {
            if (std::isfinite(ranked[i].baseScore) && ranked[i].baseScore > 0.0) {
                bmVals.push_back(ranked[i].baseScore);
            }
            if (ranked[i].docId < index.chunks.size()) {
                const Chunk& ch = index.chunks[ranked[i].docId];
                const std::string rel = relativeRepoPath(ch.filePath, repositoryRoot, rootPrefix);
                const auto rToks = tokenize(rel);
                const double ps = computePathAndSymbolMatch(rel, ch, intent, rToks, index);
                prePathSym[i] = ps;
                if (ps > bestPoolPathSym) bestPoolPathSym = ps;
            }
        }
        if (bmVals.size() >= 5) {
            std::nth_element(bmVals.begin(), bmVals.begin() + 4, bmVals.end(), std::greater<double>());
            fifthBm25 = bmVals[4];
        }
    }
    double poolCertainty = 0.0;
    if (tier != "episodic") {
        if (bestPoolPathSym >= 0.45) {
            poolCertainty = std::max(poolCertainty, std::min(0.92, 0.55 + 0.85 * (bestPoolPathSym - 0.45)));
        }
        if (bestPoolPathSym >= 0.25 && maxBm25 >= 10.0 && fifthBm25 > 0.0 && (maxBm25 / fifthBm25) >= 1.35) {
            poolCertainty = std::max(poolCertainty, 0.72);
        }
    }
    const double semCertainty = (tier == "episodic")
        ? 0.0
        : std::min(0.95, std::max(querySymbolCert, poolCertainty));
    const double semGate = 1.0 - semCertainty;

    // Precompute exact query-token masks for AGMMAP01 chunks in O(nTokens * log V)
    // instead of re-tokenizing up to 2,800 bytes per candidate chunk on every query.
    std::vector<uint32_t> mappedDocMask(ranked.size(), 0U);
    if (nTokens > 0 && index.hasMappedTerms() && index.mmapView && !ranked.empty()) {
        std::unordered_map<size_t, size_t> docToRankIdx;
        docToRankIdx.reserve(ranked.size() * 2 + 8);
        for (size_t i = 0; i < ranked.size(); ++i) {
            if (ranked[i].docId < index.chunks.size() &&
                !index.chunks[ranked[i].docId].snapshotText &&
                index.chunks[ranked[i].docId].mmapContentPtr != nullptr) {
                docToRankIdx.emplace(ranked[i].docId, i);
            }
        }
        if (!docToRankIdx.empty()) {
            for (size_t t = 0; t < nTokens; ++t) {
                const uint32_t bit = 1U << t;
                const auto termOpt = index.mmapView->findTerm(intent.highSignalTokens[t]);
                if (!termOpt.has_value()) continue;
                const uint32_t start = termOpt->postingStart;
                const uint32_t count = termOpt->postingCount;
                for (uint32_t p = 0; p < count; ++p) {
                    const auto post = index.mmapView->postingRec(start + p);
                    const auto it = docToRankIdx.find(static_cast<size_t>(post.docId));
                    if (it != docToRankIdx.end()) mappedDocMask[it->second] |= bit;
                }
            }
        }
    }

    double bestRawFly = 0.0;
    double bestRawSemCos = 0.0;
    double bestRawQcov = 0.0;
    double bestIdfQcov = 0.0;
    metas.resize(ranked.size());
    for (size_t i = 0; i < ranked.size(); ++i) {
        auto& cand = ranked[i];
        if (cand.docId >= index.chunks.size()) continue;
        const Chunk& chunk = index.chunks[cand.docId];
        const std::string rel = relativeRepoPath(chunk.filePath, repositoryRoot, rootPrefix);

        const bool isCuratedMem = lowerEvidenceText(rel).rfind(".agents/memory/", 0) == 0;
        const double cleanBase = (std::isfinite(cand.baseScore) && cand.baseScore > 0.0) ? cand.baseScore : 0.0;
        const double linearBm25 = (maxBm25 > 0.0 && cleanBase > 0.0)
            ? std::min(1.0, cleanBase / maxBm25)
            : 0.0;
        const double logBm25 = (maxBm25 > 0.0 && cleanBase > 0.0)
            ? std::min(1.0, std::log1p(cleanBase) / std::log1p(maxBm25))
            : 0.0;
        const double bm25Norm = 0.78 * linearBm25 + 0.22 * logBm25;

        const EvidenceDocumentRole docRole = evidenceDocumentRole(chunk.filePath, repositoryRoot);
        if (!cand.requiredCorrection && cand.selectionPriority < 3) {
            if (docRole == EvidenceDocumentRole::generated_panorama ||
                docRole == EvidenceDocumentRole::external_material ||
                (docRole == EvidenceDocumentRole::historical_material && !intent.asksHistory && !isCuratedMem)) {
                cand.selectionPriority = 0;
            } else if (isCuratedMem && linearBm25 >= 0.85 && cand.selectionPriority >= 2) {
                cand.selectionPriority = 2;
            } else {
                cand.selectionPriority = 1;
            }
        }
        const auto relTokens = tokenize(rel);
        const double pathSym = (semActive && tier != "episodic" && i < prePathSym.size())
            ? prePathSym[i]
            : computePathAndSymbolMatch(rel, chunk, intent, relTokens, index);

        // Reuse already-indexed chunk tokens or precomputed AGMMAP01 posting masks
        uint32_t mask = 0U;
        if (nTokens > 0) {
            for (const auto& pt : relTokens) {
                const auto it = tokenBit.find(pt);
                if (it != tokenBit.end()) mask |= it->second;
            }
            if (!chunk.snapshotText && chunk.mmapContentPtr != nullptr && index.hasMappedTerms()) {
                mask |= mappedDocMask[i];
            } else if (!chunk.snapshotText && !chunk.mmapContentPtr && chunk.tokenCount() > 0) {
                const size_t lim = std::min<size_t>(chunk.tokenCount(), 400);
                for (size_t t = 0; t < lim; ++t) {
                    const auto it = tokenBit.find(chunk.tokenAt(t));
                    if (it != tokenBit.end()) mask |= it->second;
                }
            } else {
                const auto chunkToks = tokenize(chunk.text().substr(0, std::min<size_t>(chunk.text().size(), 2800)));
                for (const auto& bt : chunkToks) {
                    const auto it = tokenBit.find(bt);
                    if (it != tokenBit.end()) mask |= it->second;
                }
            }
        }
        const double qCov = (nTokens > 0)
            ? static_cast<double>(anisguard_flyhash::portablePopcount64(mask)) / static_cast<double>(nTokens)
            : 0.0;
        if (qCov > bestRawQcov) bestRawQcov = qCov;
        double idfQcov = qCov;
        if (nTokens > 0 && totalIdfWeight > 0.0) {
            double matchedIdf = 0.0;
            for (size_t t = 0; t < nTokens; ++t) {
                if ((mask & (1U << t)) != 0U) matchedIdf += tokenIdfWeight[t];
            }
            idfQcov = matchedIdf / totalIdfWeight;
            if (idfQcov > bestIdfQcov) bestIdfQcov = idfQcov;
        }

        double pprNorm = 0.0;
        if (usePpr) {
            const auto pit = pprScores.find(rel);
            if (pit != pprScores.end()) pprNorm = pit->second * pprIntentScale;
        }
        const double cleanAssoc = (std::isfinite(cand.associationScore) && cand.associationScore > 0.0) ? cand.associationScore : 0.0;
        const double assocNorm = (maxAssoc > 0.0 && cleanAssoc > 0.0)
            ? std::min(1.0, std::log1p(cleanAssoc) / std::log1p(maxAssoc))
            : 0.0;
        const double roleSuit = std::min(
            1.28, continuousRoleSuitability(rel, intent) * circuitRoleMultiplier(rel)
        );

        double flySimNorm = 0.0;
        if (useFlyHash && hasFlyAvailable) {
            metas[i].flyCode = copyFlyDoc(cand.docId);
            const double rawFly = anisguard_flyhash::flySimilarity(queryFly, metas[i].flyCode);
            // Subtract the 4.7% random 1024-bit WTA floor and rescale to [0, 1]
            flySimNorm = std::max(0.0, std::min(1.0, (rawFly - 0.047) / 0.353));
            if (flySimNorm > bestRawFly) bestRawFly = flySimNorm;
        }

        double m2vSimNorm = 0.0;
        if (semActive && i < rawSemByCand.size()) {
            const double rawSemCos = rawSemByCand[i];
            if (rawSemCos > bestRawSemCos) bestRawSemCos = rawSemCos;
            m2vSimNorm = std::max(0.0, std::min(1.0, (rawSemCos - 0.22) / 0.36));
        }
        const bool isProseDocOnCodeQuery =
            (tier != "episodic") && !intent.asksMemory && !intent.asksHistory &&
            !hasCodeExtension(lowerEvidenceText(rel));
        const double codeProseMult = isProseDocOnCodeQuery ? 0.35 : 1.0;
        const double gatedM2v = m2vSimNorm * semGate * codeProseMult;
        const double semanticSlot = semActive ? gatedM2v : flySimNorm;

        double outcomePrior = 0.0;
        if (!pathBoosts.empty()) {
            const auto hit = pathBoosts.find(rel);
            if (hit != pathBoosts.end()) {
                outcomePrior = std::min(1.0, hit->second / 0.35);
            }
        }

        const std::array<double, kFeatureDim> f = {
            bm25Norm, pathSym, idfQcov, pprNorm, assocNorm, roleSuit, semanticSlot, outcomePrior
        };
        double linear = 0.0;
        for (size_t k = 0; k < kFeatureDim; ++k) {
            linear += weights.w[k] * f[k];
        }
        if (semActive && m2vSimNorm > 0.12 && !intent.asksHistory) {
            if (tier == "episodic") {
                linear += 0.22 * m2vSimNorm;
            } else if (bm25Norm < 0.25 && pathSym < 0.15 && bestPoolPathSym < 0.35 && m2vSimNorm >= 0.20) {
                linear += 0.28 * semGate * codeProseMult * m2vSimNorm;
            } else if (bestPoolPathSym < 0.45) {
                linear += 0.08 * semGate * codeProseMult * m2vSimNorm;
            }
        }
        const double softGate = 0.35 + 0.65 * std::min(1.24, roleSuit);
        cand.score = std::max(1e-6, linear * softGate * 20.0);
        if (!parsedNeg.negatedTargets.empty() &&
            matchesNegatedTarget(rel, parsedNeg.negatedTargets)) {
            cand.score = std::max(1e-6, cand.score * 0.05);
            cand.selectionPriority = 0;
        }

        metas[i].relPath = rel;
        metas[i].features = f;
        metas[i].pprScore = pprNorm;
        metas[i].coveredMask = mask;
    }

    if (outLowConfidence && !metas.empty()) {
        double bestPathSym = 0.0;
        for (const auto& m : metas) {
            if (m.features[1] > bestPathSym) bestPathSym = m.features[1];
        }
        // CRAG confidence gate: signal LOW_CONFIDENCE when (a) all lexical/structural/FlyHash
        // evidence is weak, OR (b) core high-IDF query entities are absent from every retrieved
        // chunk (e.g. false-premise queries where only generic words matched).
        const bool weakAll = (maxBm25 < 1.25 && bestPathSym < 0.25 && bestRawQcov < 0.70 &&
                              bestRawFly < 0.18 && bestRawSemCos < 0.72);
        const bool missingCoreEntity = (nTokens >= 2 && bestPathSym < 0.25 &&
                                        bestIdfQcov < 0.35 && bestRawSemCos < 0.56);
        const bool weakMemoryCoverage = ((tier == "episodic" || tier == "archival" || tier == "core") &&
                                         nTokens >= 3 && bestIdfQcov < 0.38 &&
                                         bestRawQcov < 0.45 && bestRawSemCos < 0.50);
        if (weakAll || missingCoreEntity || weakMemoryCoverage) {
            *outLowConfidence = true;
        }
    }

    return metas;
}

} // namespace anisguard_v3
