#pragma once
// AnisGuard C++17 Core Module: Native Compiled Tier-Routing Probabilistic Circuit
//
// Evaluates `.agents/working/compiled-tier-circuit-v1.json` natively inside C++17
// `gem-core` with exact mathematical parity against Python `context_controller_circuit.py`.
// Eliminates the Python/C++ split brain so MCP `query_memory` and IDE hooks share
// ONE unified learned tier-routing DAG.
//
// Security & Reliability:
// - Strictly bounded JSON parser (no arbitrary recursion, hard caps matching Python:
//   MAX_NODES=20000, MAX_VARIABLES=32, MAX_CATEGORIES=64, MAX_STATE_BYTES=8 MiB).
// - Symlink rejection, DAG topological order validation (child < idx), finite non-negative
//   probabilities/weights, and exact repo_scope enforcement.
// - Allocation-minimal ASCII word/phrase cue extractor (zero ReDoS risk, fuzz-safe).

#include <algorithm>
#include <array>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <map>
#include <memory>
#include <mutex>
#include <set>
#include <string>
#include <string_view>
#include <unordered_map>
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
#include <sys/stat.h>
#endif

namespace anisguard_circuit {

namespace fs = std::filesystem;

constexpr size_t kMaxNodes = 20000;
constexpr size_t kMaxRows = 4096;
constexpr size_t kMaxVariables = 32;
constexpr size_t kMaxCategories = 64;
constexpr size_t kMaxStateBytes = 8 * 1024 * 1024;

struct TierEvidence {
    std::string intentGear;
    bool codeCue = false;
    bool historyCue = false;
    bool globalCue = false;
    bool decisionCue = false;
};

struct TierPosteriors {
    double needCore = 0.5;
    double needEpisodicPlaybook = 0.5;
    double needArchivalCold = 0.5;
    double needGlobalTier = 0.5;
    double needSourceAst = 0.5;
    bool loadedFromDisk = false;
    int observedRows = 0;
    std::string version;
    TierEvidence evidence;
};

struct CircuitNode {
    enum class Kind : uint8_t { Categorical = 0, Product = 1, Sum = 2 };
    Kind kind = Kind::Categorical;
    std::string variable;
    std::vector<double> probabilities;
    std::vector<uint32_t> children;
    std::vector<double> weights;
    // Pre-indexed variable dispatch populated at parse time (zero map lookups during inference).
    int8_t obsKind = -1;    // 0=intent_gear, 1=code_cue, 2=history_cue, 3=global_cue, 4=decision_cue
    int8_t targetIdx = -1;  // 0=need_core, 1=need_episodic_playbook, 2=need_archival_cold, 3=need_global_tier, 4=need_source_ast
};

struct CompiledTierCircuit {
    int schemaVersion = 0;
    std::string algorithmVersion;
    std::string dataVersion;
    std::string repoScope;
    std::string version;
    std::string trainingQualification;
    std::string trainingSha256;
    int observedRows = 0;
    int trainingRows = -1;
    bool hasQualityQualified = false;
    bool qualityQualified = true;
    double smoothing = -1.0;
    uint32_t root = 0;
    std::map<std::string, std::vector<std::string>> domains;
    std::vector<CircuitNode> nodes;
    std::string canonicalWithoutVersion;
    // Pre-indexed category lookup tables populated at parse time.
    std::unordered_map<std::string, int32_t> intentGearCatIdx;
    std::array<int32_t, 5> yesCatIdx = {-1, -1, -1, -1, -1};
    std::array<int32_t, 5> noCatIdx = {-1, -1, -1, -1, -1};
    std::array<int32_t, 5> targetHighCatIdx = {-1, -1, -1, -1, -1};
    std::array<size_t, 5> targetCatCount = {0, 0, 0, 0, 0};
    bool hasAllTargets = false;
    bool valid = false;
};

// ---------------------------------------------------------------------------
// Deterministic ASCII cue extractor matching Python context_controller_circuit.py
// ---------------------------------------------------------------------------
namespace detail {

inline bool isWordChar(unsigned char c) {
    return std::isalnum(c) != 0 || c == '_';
}

inline bool isAsciiSpace(unsigned char c) {
    return c == ' ' || c == '\t' || c == '\r' || c == '\n' || c == '\v' || c == '\f';
}

inline std::string toLowerAscii(std::string_view s) {
    std::string out(s.size(), '\0');
    for (size_t i = 0; i < s.size(); ++i) {
        out[i] = static_cast<char>(std::tolower(static_cast<unsigned char>(s[i])));
    }
    return out;
}

inline bool containsWord(std::string_view lower, std::string_view needle) {
    if (needle.empty() || lower.size() < needle.size()) return false;
    size_t pos = 0;
    while ((pos = lower.find(needle, pos)) != std::string_view::npos) {
        const bool leftOk = (pos == 0) || !isWordChar(static_cast<unsigned char>(lower[pos - 1]));
        const size_t after = pos + needle.size();
        const bool rightOk = (after == lower.size()) || !isWordChar(static_cast<unsigned char>(lower[after]));
        if (leftOk && rightOk) return true;
        ++pos;
    }
    return false;
}

// Match two words separated by 1+ ASCII whitespace chars with outer word boundaries.
inline bool containsPhrase2(std::string_view lower, std::string_view w1, std::string_view w2) {
    size_t pos = 0;
    while ((pos = lower.find(w1, pos)) != std::string_view::npos) {
        const bool leftOk = (pos == 0) || !isWordChar(static_cast<unsigned char>(lower[pos - 1]));
        size_t p = pos + w1.size();
        if (leftOk && p < lower.size() && isAsciiSpace(static_cast<unsigned char>(lower[p]))) {
            while (p < lower.size() && isAsciiSpace(static_cast<unsigned char>(lower[p]))) ++p;
            if (p + w2.size() <= lower.size() && lower.compare(p, w2.size(), w2) == 0) {
                const size_t after = p + w2.size();
                if (after == lower.size() || !isWordChar(static_cast<unsigned char>(lower[after]))) {
                    return true;
                }
            }
        }
        ++pos;
    }
    return false;
}

inline bool containsPhrase3(std::string_view lower, std::string_view w1, std::string_view w2, std::string_view w3) {
    size_t pos = 0;
    while ((pos = lower.find(w1, pos)) != std::string_view::npos) {
        const bool leftOk = (pos == 0) || !isWordChar(static_cast<unsigned char>(lower[pos - 1]));
        size_t p = pos + w1.size();
        if (leftOk && p < lower.size() && isAsciiSpace(static_cast<unsigned char>(lower[p]))) {
            while (p < lower.size() && isAsciiSpace(static_cast<unsigned char>(lower[p]))) ++p;
            if (p + w2.size() <= lower.size() && lower.compare(p, w2.size(), w2) == 0) {
                p += w2.size();
                if (p < lower.size() && isAsciiSpace(static_cast<unsigned char>(lower[p]))) {
                    while (p < lower.size() && isAsciiSpace(static_cast<unsigned char>(lower[p]))) ++p;
                    if (p + w3.size() <= lower.size() && lower.compare(p, w3.size(), w3) == 0) {
                        const size_t after = p + w3.size();
                        if (after == lower.size() || !isWordChar(static_cast<unsigned char>(lower[after]))) {
                            return true;
                        }
                    }
                }
            }
        }
        ++pos;
    }
    return false;
}

inline bool hasCodeExtensionToken(std::string_view lower) {
    static constexpr const char* kExts[] = {
        ".py", ".cpp", ".hpp", ".h", ".c", ".ts", ".tsx", ".js", ".mjs",
        ".ps1", ".sh", ".json", ".sql", ".md"
    };
    for (const char* ext : kExts) {
        const std::string_view ev(ext);
        size_t pos = 0;
        while ((pos = lower.find(ev, pos)) != std::string_view::npos) {
            if (pos > 0) {
                const unsigned char prev = static_cast<unsigned char>(lower[pos - 1]);
                const bool stemOk = std::isalnum(prev) != 0 || prev == '_' || prev == '.' || prev == '-';
                const size_t after = pos + ev.size();
                const bool rightOk = (after == lower.size()) || !isWordChar(static_cast<unsigned char>(lower[after]));
                if (stemOk && rightOk) return true;
            }
            ++pos;
        }
    }
    return false;
}

inline bool hasSnakeIdentifier(std::string_view lower) {
    for (size_t i = 1; i + 1 < lower.size(); ++i) {
        if (lower[i] == '_') {
            const unsigned char prev = static_cast<unsigned char>(lower[i - 1]);
            const unsigned char next = static_cast<unsigned char>(lower[i + 1]);
            if (std::isalpha(prev) != 0 && (std::isalnum(next) != 0 || next == '_')) {
                return true;
            }
        }
    }
    return false;
}

inline bool matchCodeCue(std::string_view lower) {
    if (hasCodeExtensionToken(lower) || hasSnakeIdentifier(lower)) return true;
    static constexpr const char* kWords[] = {
        "fix", "bug", "error", "crash", "compile", "build", "refactor", "test", "pytest",
        "function", "class", "module", "hook", "index", "ranker", "sqlite", "hela", "pdgd",
        "gem-core", "server.py", "server.ps1", "turn_router", "adaptive_lod", "cold_archive", "circuit"
    };
    for (const char* w : kWords) {
        if (containsWord(lower, w)) return true;
    }
    return false;
}

inline bool matchHistoryCue(std::string_view lower) {
    static constexpr const char* kWords[] = {
        "earlier", "previously", "history", "historical", "archive", "archived",
        "october", "november", "september", "rollback", "revert"
    };
    for (const char* w : kWords) {
        if (containsWord(lower, w)) return true;
    }
    if (containsPhrase2(lower, "cold", "store") ||
        containsPhrase2(lower, "before", "compact") ||
        containsPhrase2(lower, "before", "compaction") ||
        containsPhrase3(lower, "before", "the", "refactor") ||
        containsPhrase3(lower, "before", "the", "migration") ||
        containsPhrase3(lower, "before", "the", "rewrite") ||
        containsPhrase3(lower, "before", "the", "change") ||
        containsPhrase3(lower, "before", "the", "upgrade") ||
        containsPhrase3(lower, "before", "we", "changed") ||
        containsPhrase3(lower, "before", "we", "switched") ||
        containsPhrase3(lower, "before", "we", "moved") ||
        containsPhrase3(lower, "before", "we", "removed") ||
        containsPhrase2(lower, "last", "week") ||
        containsPhrase2(lower, "last", "month") ||
        containsPhrase2(lower, "what", "prompted") ||
        containsPhrase2(lower, "removed", "in") ||
        containsPhrase2(lower, "deleted", "in") ||
        containsPhrase2(lower, "original", "design") ||
        containsPhrase2(lower, "previous", "version") ||
        containsPhrase3(lower, "why", "did", "we")) {
        return true;
    }
    return false;
}

inline bool matchGlobalCue(std::string_view lower) {
    static constexpr const char* kWords[] = {
        "global", "workstation", "machine", "fleet", "cross-repo", "peer-workstation", "peerworkstation",
        "windows", "win11", "vm", "mingw", "powershell", "plugin", "mcp_config",
        "antigravity", "codex", "claude", "installer", "daemon"
    };
    for (const char* w : kWords) {
        if (containsWord(lower, w)) return true;
    }
    if (containsPhrase2(lower, "cross", "repo") ||
        containsPhrase2(lower, "neutral", "bench") ||
        containsPhrase2(lower, "public", "release")) {
        return true;
    }
    return false;
}

inline bool matchDecisionCue(std::string_view lower) {
    static constexpr const char* kWords[] = {
        "architecture", "design", "contract", "invariant", "policy", "rule", "playbook", "pattern",
        "why", "decision", "tradeoff", "guardrail", "hybrid", "pipeline", "tier", "budget",
        "learning", "algorithm", "rag", "compiler"
    };
    for (const char* w : kWords) {
        if (containsWord(lower, w)) return true;
    }
    return containsPhrase2(lower, "root", "cause");
}

inline std::string inferGearFromPrompt(std::string_view lower, bool historyCue, bool decisionCue) {
    if (historyCue) return "historical_recall";
    static constexpr const char* kVerify[] = {
        "verify", "pytest", "smoke", "gate", "audit", "check", "benchmark", "replay"
    };
    for (const char* w : kVerify) {
        if (containsWord(lower, w)) return "verification";
    }
    static constexpr const char* kBug[] = {
        "bug", "error", "fail", "crash", "broken", "bleed", "leak", "ghost", "debug",
        "diagnos", "diagnose", "diagnosis", "diagnostic", "diagnostics"
    };
    for (const char* w : kBug) {
        if (containsWord(lower, w)) return "bug_investigation";
    }
    static constexpr const char* kPlan[] = {
        "plan", "roadmap", "seam", "milestone", "checklist", "design",
        "architect", "architecture", "architectural"
    };
    for (const char* w : kPlan) {
        if (containsWord(lower, w)) {
            return decisionCue ? "architecture_design" : "planning";
        }
    }
    static constexpr const char* kEdit[] = {
        "edit", "fix", "implement", "wire", "restore", "add", "update", "build", "refactor", "prune"
    };
    for (const char* w : kEdit) {
        if (containsWord(lower, w)) return "code_edit";
    }
    return "general";
}

inline bool isCircuitSymlink(const fs::path& p) {
#ifdef _WIN32
    const DWORD attrs = ::GetFileAttributesW(p.wstring().c_str());
    return attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_REPARSE_POINT) != 0;
#else
    struct stat st{};
    return ::lstat(p.c_str(), &st) == 0 && S_ISLNK(st.st_mode);
#endif
}

inline uint32_t rotr32(uint32_t v, uint32_t c) {
    c &= 31U;
    if (c == 0U) return v;
    const uint32_t lowMask = (1U << c) - 1U;
    return (v >> c) | ((v & lowMask) << (32U - c));
}

inline std::string circuitSha256Hex(std::string_view input) {
    static constexpr std::array<uint32_t, 64> k = {
        0x428a2f98U, 0x71374491U, 0xb5c0fbcfU, 0xe9b5dba5U, 0x3956c25bU, 0x59f111f1U, 0x923f82a4U, 0xab1c5ed5U,
        0xd807aa98U, 0x12835b01U, 0x243185beU, 0x550c7dc3U, 0x72be5d74U, 0x80deb1feU, 0x9bdc06a7U, 0xc19bf174U,
        0xe49b69c1U, 0xefbe4786U, 0x0fc19dc6U, 0x240ca1ccU, 0x2de92c6fU, 0x4a7484aaU, 0x5cb0a9dcU, 0x76f988daU,
        0x983e5152U, 0xa831c66dU, 0xb00327c8U, 0xbf597fc7U, 0xc6e00bf3U, 0xd5a79147U, 0x06ca6351U, 0x14292967U,
        0x27b70a85U, 0x2e1b2138U, 0x4d2c6dfcU, 0x53380d13U, 0x650a7354U, 0x766a0abbU, 0x81c2c92eU, 0x92722c85U,
        0xa2bfe8a1U, 0xa81a664bU, 0xc24b8b70U, 0xc76c51a3U, 0xd192e819U, 0xd6990624U, 0xf40e3585U, 0x106aa070U,
        0x19a4c116U, 0x1e376c08U, 0x2748774cU, 0x34b0bcb5U, 0x391c0cb3U, 0x4ed8aa4aU, 0x5b9cca4fU, 0x682e6ff3U,
        0x748f82eeU, 0x78a5636fU, 0x84c87814U, 0x8cc70208U, 0x90befffaU, 0xa4506cebU, 0xbef9a3f7U, 0xc67178f2U
    };
    uint32_t h[8] = {
        0x6a09e667U, 0xbb67ae85U, 0x3c6ef372U, 0xa54ff53aU,
        0x510e527fU, 0x9b05688cU, 0x1f83d9abU, 0x5be0cd19U
    };
    const uint64_t bitLen = static_cast<uint64_t>(input.size()) * 8ULL;
    const size_t padBlocks = ((input.size() + 9ULL + 63ULL) / 64ULL) * 64ULL;
    std::vector<uint8_t> buf(padBlocks, 0U);
    if (!input.empty()) std::memcpy(buf.data(), input.data(), input.size());
    buf[input.size()] = 0x80U;
    for (int i = 0; i < 8; ++i) {
        buf[padBlocks - 1U - static_cast<size_t>(i)] = static_cast<uint8_t>((bitLen >> (i * 8)) & 0xFFU);
    }
    uint32_t w[64]{};
    for (size_t off = 0; off < padBlocks; off += 64) {
        for (size_t i = 0; i < 16; ++i) {
            w[i] = (static_cast<uint32_t>(buf[off + i * 4]) << 24) |
                   (static_cast<uint32_t>(buf[off + i * 4 + 1]) << 16) |
                   (static_cast<uint32_t>(buf[off + i * 4 + 2]) << 8) |
                   static_cast<uint32_t>(buf[off + i * 4 + 3]);
        }
        for (size_t i = 16; i < 64; ++i) {
            const uint32_t s0 = rotr32(w[i - 15], 7) ^ rotr32(w[i - 15], 18) ^ (w[i - 15] >> 3);
            const uint32_t s1 = rotr32(w[i - 2], 17) ^ rotr32(w[i - 2], 19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16] + s0 + w[i - 7] + s1;
        }
        uint32_t a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], hh = h[7];
        for (size_t i = 0; i < 64; ++i) {
            const uint32_t S1 = rotr32(e, 6) ^ rotr32(e, 11) ^ rotr32(e, 25);
            const uint32_t ch = (e & f) ^ ((~e) & g);
            const uint32_t temp1 = hh + S1 + ch + k[i] + w[i];
            const uint32_t S0 = rotr32(a, 2) ^ rotr32(a, 13) ^ rotr32(a, 22);
            const uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
            const uint32_t temp2 = S0 + maj;
            hh = g; g = f; f = e; e = d + temp1;
            d = c; c = b; b = a; a = temp1 + temp2;
        }
        h[0] += a; h[1] += b; h[2] += c; h[3] += d;
        h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
    }
    static constexpr char kHex[] = "0123456789abcdef";
    std::string out(64, '0');
    for (size_t i = 0; i < 8; ++i) {
        for (int n = 0; n < 8; ++n) {
            out[i * 8 + static_cast<size_t>(n)] = kHex[(h[i] >> ((7 - n) * 4)) & 0xFU];
        }
    }
    return out;
}

inline std::string encodeCanonicalJsonString(std::string_view text) {
    std::string out;
    out.reserve(text.size() + 2);
    out.push_back('"');
    static constexpr char kHex[] = "0123456789abcdef";
    for (char raw : text) {
        const unsigned char c = static_cast<unsigned char>(raw);
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (c < 0x20U) {
                    out += "\\u00";
                    out.push_back(kHex[(c >> 4) & 0x0FU]);
                    out.push_back(kHex[c & 0x0FU]);
                } else {
                    out.push_back(raw);
                }
                break;
        }
    }
    out.push_back('"');
    return out;
}

inline bool isLowerHex64(std::string_view s) {
    if (s.size() != 64) return false;
    for (char c : s) {
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
    }
    return true;
}

// ---------------------------------------------------------------------------
// Minimal bounded recursive-descent JSON parser for compiled-tier-circuit-v1.json
// ---------------------------------------------------------------------------
class BoundedJsonReader {
public:
    explicit BoundedJsonReader(std::string_view src) : s_(src) {}

    bool parseCircuit(CompiledTierCircuit& out) {
        skipWs();
        if (!consume('{')) return false;
        skipWs();
        if (peek() == '}') {
            ++pos_;
            return false;
        }
        size_t topFields = 0;
        while (pos_ < s_.size()) {
            if (++topFields > 32) return false;
            std::string key;
            if (!parseString(key)) return false;
            skipWs();
            if (!consume(':')) return false;
            skipWs();
            if (key == "schema_version") {
                double v = 0.0;
                if (!parseNumber(v) || !std::isfinite(v) || std::floor(v) != v || v < 0.0 || v > 1000000.0) {
                    return false;
                }
                out.schemaVersion = static_cast<int>(v);
            } else if (key == "algorithm_version") {
                if (!parseString(out.algorithmVersion)) return false;
            } else if (key == "data_version") {
                if (peek() == 'n') {
                    if (s_.compare(pos_, 4, "null") != 0) return false;
                    pos_ += 4;
                    out.dataVersion.clear();
                } else {
                    if (!parseString(out.dataVersion)) return false;
                }
            } else if (key == "repo_scope") {
                if (!parseString(out.repoScope)) return false;
            } else if (key == "version") {
                if (!parseString(out.version)) return false;
            } else if (key == "training_qualification") {
                if (!parseString(out.trainingQualification)) return false;
            } else if (key == "training_sha256") {
                if (!parseString(out.trainingSha256)) return false;
            } else if (key == "quality_qualified") {
                if (s_.compare(pos_, 4, "true") == 0) {
                    pos_ += 4;
                    out.hasQualityQualified = true;
                    out.qualityQualified = true;
                } else if (s_.compare(pos_, 5, "false") == 0) {
                    pos_ += 5;
                    out.hasQualityQualified = true;
                    out.qualityQualified = false;
                } else {
                    return false;
                }
            } else if (key == "smoothing") {
                double v = 0.0;
                if (!parseNumber(v) || !std::isfinite(v) || v < 0.0 || v > 1000000.0) return false;
                out.smoothing = v;
            } else if (key == "training_rows") {
                double v = 0.0;
                if (!parseNumber(v) || !std::isfinite(v) || std::floor(v) != v ||
                    v < 0.0 || v > static_cast<double>(kMaxRows)) {
                    return false;
                }
                out.trainingRows = static_cast<int>(v);
            } else if (key == "observed_rows") {
                double v = 0.0;
                if (!parseNumber(v) || !std::isfinite(v) || std::floor(v) != v ||
                    v < 0.0 || v > static_cast<double>(kMaxRows)) {
                    return false;
                }
                out.observedRows = static_cast<int>(v);
            } else if (key == "root") {
                double v = 0.0;
                if (!parseNumber(v) || !std::isfinite(v) || std::floor(v) != v ||
                    v < 0.0 || v > static_cast<double>(kMaxNodes)) {
                    return false;
                }
                out.root = static_cast<uint32_t>(v);
            } else if (key == "domains") {
                if (!parseDomains(out.domains)) return false;
            } else if (key == "nodes") {
                if (!parseNodes(out.nodes)) return false;
            } else {
                if (!skipValue(0)) return false;
            }
            skipWs();
            if (consume(',')) {
                skipWs();
                continue;
            }
            if (consume('}')) {
                skipWs();
                return pos_ == s_.size();
            }
            return false;
        }
        return false;
    }

    // Re-serialize any valid JSON object in Python canonical order (sort_keys=True,
    // separators=(",", ":"), ensure_ascii=False), omitting top-level "version".
    bool canonicalizeObjectWithoutVersion(std::string& outCanonical) {
        pos_ = 0;
        skipWs();
        if (!consume('{')) return false;
        skipWs();
        std::map<std::string, std::string> topEntries;
        if (!consume('}')) {
            while (pos_ < s_.size()) {
                std::string key;
                if (!parseString(key)) return false;
                skipWs();
                if (!consume(':')) return false;
                std::string valCanon;
                if (!canonicalizeValue(valCanon, 0)) return false;
                if (key != "version") {
                    topEntries[key] = std::move(valCanon);
                }
                skipWs();
                if (consume(',')) {
                    skipWs();
                    continue;
                }
                if (!consume('}')) return false;
                break;
            }
        }
        skipWs();
        if (pos_ != s_.size()) return false;
        outCanonical.clear();
        outCanonical.push_back('{');
        bool first = true;
        for (const auto& kv : topEntries) {
            if (!first) outCanonical.push_back(',');
            outCanonical += encodeCanonicalJsonString(kv.first);
            outCanonical.push_back(':');
            outCanonical += kv.second;
            first = false;
        }
        outCanonical.push_back('}');
        return outCanonical.size() <= kMaxStateBytes;
    }

private:
    static constexpr int kMaxDepth = 24;

    void skipWs() {
        while (pos_ < s_.size() && isAsciiSpace(static_cast<unsigned char>(s_[pos_]))) ++pos_;
    }

    char peek() const { return pos_ < s_.size() ? s_[pos_] : '\0'; }

    bool consume(char c) {
        if (pos_ < s_.size() && s_[pos_] == c) {
            ++pos_;
            return true;
        }
        return false;
    }

    bool parseString(std::string& out) {
        out.clear();
        if (!consume('"')) return false;
        while (pos_ < s_.size()) {
            const char c = s_[pos_++];
            if (c == '"') return true;
            if (c == '\\') {
                if (pos_ >= s_.size()) return false;
                const char esc = s_[pos_++];
                switch (esc) {
                    case '"': case '\\': case '/': out.push_back(esc); break;
                    case 'b': out.push_back('\b'); break;
                    case 'f': out.push_back('\f'); break;
                    case 'n': out.push_back('\n'); break;
                    case 'r': out.push_back('\r'); break;
                    case 't': out.push_back('\t'); break;
                    case 'u': {
                        auto parseHex4 = [&](uint32_t& codeOut) -> bool {
                            if (pos_ + 4 > s_.size()) return false;
                            uint32_t v = 0;
                            for (int i = 0; i < 4; ++i) {
                                const char h = s_[pos_++];
                                v <<= 4;
                                if (h >= '0' && h <= '9') v |= static_cast<uint32_t>(h - '0');
                                else if (h >= 'a' && h <= 'f') v |= static_cast<uint32_t>(10 + (h - 'a'));
                                else if (h >= 'A' && h <= 'F') v |= static_cast<uint32_t>(10 + (h - 'A'));
                                else return false;
                            }
                            codeOut = v;
                            return true;
                        };
                        uint32_t cp = 0;
                        if (!parseHex4(cp)) return false;
                        if (cp >= 0xD800U && cp <= 0xDBFFU) {
                            if (pos_ + 2 > s_.size() || s_[pos_] != '\\' || s_[pos_ + 1] != 'u') {
                                return false;
                            }
                            pos_ += 2;
                            uint32_t low = 0;
                            if (!parseHex4(low) || low < 0xDC00U || low > 0xDFFFU) {
                                return false;
                            }
                            cp = 0x10000U + (((cp - 0xD800U) << 10) | (low - 0xDC00U));
                        } else if (cp >= 0xDC00U && cp <= 0xDFFFU) {
                            return false;
                        }
                        if (cp < 0x80U) {
                            out.push_back(static_cast<char>(cp));
                        } else if (cp < 0x800U) {
                            out.push_back(static_cast<char>(0xC0U | (cp >> 6)));
                            out.push_back(static_cast<char>(0x80U | (cp & 0x3FU)));
                        } else if (cp < 0x10000U) {
                            out.push_back(static_cast<char>(0xE0U | (cp >> 12)));
                            out.push_back(static_cast<char>(0x80U | ((cp >> 6) & 0x3FU)));
                            out.push_back(static_cast<char>(0x80U | (cp & 0x3FU)));
                        } else if (cp <= 0x10FFFFU) {
                            out.push_back(static_cast<char>(0xF0U | (cp >> 18)));
                            out.push_back(static_cast<char>(0x80U | ((cp >> 12) & 0x3FU)));
                            out.push_back(static_cast<char>(0x80U | ((cp >> 6) & 0x3FU)));
                            out.push_back(static_cast<char>(0x80U | (cp & 0x3FU)));
                        } else {
                            return false;
                        }
                        break;
                    }
                    default: return false;
                }
            } else {
                if (static_cast<unsigned char>(c) < 0x20U) return false;
                out.push_back(c);
            }
            if (out.size() > 8192) return false;
        }
        return false;
    }

    bool parseNumber(double& out) {
        const size_t start = pos_;
        if (pos_ < s_.size() && s_[pos_] == '-') ++pos_;
        if (pos_ >= s_.size() || !std::isdigit(static_cast<unsigned char>(s_[pos_]))) return false;
        while (pos_ < s_.size() && std::isdigit(static_cast<unsigned char>(s_[pos_]))) ++pos_;
        if (pos_ < s_.size() && s_[pos_] == '.') {
            ++pos_;
            if (pos_ >= s_.size() || !std::isdigit(static_cast<unsigned char>(s_[pos_]))) return false;
            while (pos_ < s_.size() && std::isdigit(static_cast<unsigned char>(s_[pos_]))) ++pos_;
        }
        if (pos_ < s_.size() && (s_[pos_] == 'e' || s_[pos_] == 'E')) {
            ++pos_;
            if (pos_ < s_.size() && (s_[pos_] == '+' || s_[pos_] == '-')) ++pos_;
            if (pos_ >= s_.size() || !std::isdigit(static_cast<unsigned char>(s_[pos_]))) return false;
            while (pos_ < s_.size() && std::isdigit(static_cast<unsigned char>(s_[pos_]))) ++pos_;
        }
        const size_t len = pos_ - start;
        if (len == 0 || len > 64) return false;
        std::string tmp(s_.substr(start, len));
        char* endp = nullptr;
        out = std::strtod(tmp.c_str(), &endp);
        if (!endp || *endp != '\0' || !std::isfinite(out)) return false;
        return true;
    }

    bool parseDoubleArray(std::vector<double>& arr, size_t maxCount) {
        arr.clear();
        if (!consume('[')) return false;
        skipWs();
        if (consume(']')) return true;
        while (pos_ < s_.size()) {
            if (arr.size() >= maxCount) return false;
            double v = 0.0;
            if (!parseNumber(v)) return false;
            arr.push_back(v);
            skipWs();
            if (consume(',')) { skipWs(); continue; }
            return consume(']');
        }
        return false;
    }

    bool parseUintArray(std::vector<uint32_t>& arr, size_t maxCount) {
        arr.clear();
        if (!consume('[')) return false;
        skipWs();
        if (consume(']')) return true;
        while (pos_ < s_.size()) {
            if (arr.size() >= maxCount) return false;
            double v = 0.0;
            if (!parseNumber(v) || v < 0.0 || v > static_cast<double>(kMaxNodes) || std::floor(v) != v) {
                return false;
            }
            arr.push_back(static_cast<uint32_t>(v));
            skipWs();
            if (consume(',')) { skipWs(); continue; }
            return consume(']');
        }
        return false;
    }

    bool parseStringArray(std::vector<std::string>& arr, size_t maxCount) {
        arr.clear();
        if (!consume('[')) return false;
        skipWs();
        if (consume(']')) return true;
        while (pos_ < s_.size()) {
            if (arr.size() >= maxCount) return false;
            std::string item;
            if (!parseString(item)) return false;
            arr.push_back(std::move(item));
            skipWs();
            if (consume(',')) { skipWs(); continue; }
            return consume(']');
        }
        return false;
    }

    bool parseDomains(std::map<std::string, std::vector<std::string>>& domains) {
        domains.clear();
        if (!consume('{')) return false;
        skipWs();
        if (consume('}')) return true;
        while (pos_ < s_.size()) {
            if (domains.size() >= kMaxVariables) return false;
            std::string varName;
            if (!parseString(varName)) return false;
            skipWs();
            if (!consume(':')) return false;
            skipWs();
            std::vector<std::string> cats;
            if (!parseStringArray(cats, kMaxCategories)) return false;
            domains.emplace(std::move(varName), std::move(cats));
            skipWs();
            if (consume(',')) { skipWs(); continue; }
            return consume('}');
        }
        return false;
    }

    bool parseNode(CircuitNode& node) {
        if (!consume('{')) return false;
        skipWs();
        bool hasKind = false;
        std::string kindStr;
        while (pos_ < s_.size()) {
            std::string key;
            if (!parseString(key)) return false;
            skipWs();
            if (!consume(':')) return false;
            skipWs();
            if (key == "kind") {
                if (!parseString(kindStr)) return false;
                hasKind = true;
            } else if (key == "variable") {
                if (!parseString(node.variable)) return false;
            } else if (key == "probabilities") {
                if (!parseDoubleArray(node.probabilities, kMaxCategories)) return false;
            } else if (key == "children") {
                if (!parseUintArray(node.children, kMaxRows + 1)) return false;
            } else if (key == "weights") {
                if (!parseDoubleArray(node.weights, kMaxRows + 1)) return false;
            } else {
                if (!skipValue(0)) return false;
            }
            skipWs();
            if (consume(',')) { skipWs(); continue; }
            if (consume('}')) {
                if (!hasKind) return false;
                if (kindStr == "categorical") node.kind = CircuitNode::Kind::Categorical;
                else if (kindStr == "product") node.kind = CircuitNode::Kind::Product;
                else if (kindStr == "sum") node.kind = CircuitNode::Kind::Sum;
                else return false;
                return true;
            }
            return false;
        }
        return false;
    }

    bool parseNodes(std::vector<CircuitNode>& nodes) {
        nodes.clear();
        if (!consume('[')) return false;
        skipWs();
        if (consume(']')) return true;
        while (pos_ < s_.size()) {
            if (nodes.size() >= kMaxNodes) return false;
            CircuitNode node;
            if (!parseNode(node)) return false;
            nodes.push_back(std::move(node));
            skipWs();
            if (consume(',')) { skipWs(); continue; }
            return consume(']');
        }
        return false;
    }

    bool skipValue(int depth) {
        if (depth > kMaxDepth) return false;
        skipWs();
        const char c = peek();
        if (c == '"') {
            std::string dummy;
            return parseString(dummy);
        }
        if (c == '{') {
            ++pos_;
            skipWs();
            if (consume('}')) return true;
            while (pos_ < s_.size()) {
                std::string k;
                if (!parseString(k)) return false;
                skipWs();
                if (!consume(':')) return false;
                if (!skipValue(depth + 1)) return false;
                skipWs();
                if (consume(',')) { skipWs(); continue; }
                return consume('}');
            }
            return false;
        }
        if (c == '[') {
            ++pos_;
            skipWs();
            if (consume(']')) return true;
            while (pos_ < s_.size()) {
                if (!skipValue(depth + 1)) return false;
                skipWs();
                if (consume(',')) { skipWs(); continue; }
                return consume(']');
            }
            return false;
        }
        if (s_.compare(pos_, 4, "true") == 0) { pos_ += 4; return true; }
        if (s_.compare(pos_, 5, "false") == 0) { pos_ += 5; return true; }
        if (s_.compare(pos_, 4, "null") == 0) { pos_ += 4; return true; }
        double num = 0.0;
        return parseNumber(num);
    }

    bool canonicalizeValue(std::string& out, int depth) {
        if (depth > kMaxDepth) return false;
        skipWs();
        const char c = peek();
        if (c == '"') {
            std::string decoded;
            if (!parseString(decoded)) return false;
            out = encodeCanonicalJsonString(decoded);
            return true;
        }
        if (c == '{') {
            ++pos_;
            skipWs();
            std::map<std::string, std::string> entries;
            if (!consume('}')) {
                while (pos_ < s_.size()) {
                    std::string k;
                    if (!parseString(k)) return false;
                    skipWs();
                    if (!consume(':')) return false;
                    std::string v;
                    if (!canonicalizeValue(v, depth + 1)) return false;
                    entries[std::move(k)] = std::move(v);
                    skipWs();
                    if (consume(',')) { skipWs(); continue; }
                    if (!consume('}')) return false;
                    break;
                }
            }
            out.clear();
            out.push_back('{');
            bool first = true;
            for (const auto& kv : entries) {
                if (!first) out.push_back(',');
                out += encodeCanonicalJsonString(kv.first);
                out.push_back(':');
                out += kv.second;
                first = false;
            }
            out.push_back('}');
            return out.size() <= kMaxStateBytes;
        }
        if (c == '[') {
            ++pos_;
            skipWs();
            out.clear();
            out.push_back('[');
            if (!consume(']')) {
                bool first = true;
                while (pos_ < s_.size()) {
                    std::string elem;
                    if (!canonicalizeValue(elem, depth + 1)) return false;
                    if (!first) out.push_back(',');
                    out += elem;
                    first = false;
                    if (out.size() > kMaxStateBytes) return false;
                    skipWs();
                    if (consume(',')) { skipWs(); continue; }
                    if (!consume(']')) return false;
                    break;
                }
            }
            out.push_back(']');
            return true;
        }
        if (s_.compare(pos_, 4, "true") == 0) { pos_ += 4; out = "true"; return true; }
        if (s_.compare(pos_, 5, "false") == 0) { pos_ += 5; out = "false"; return true; }
        if (s_.compare(pos_, 4, "null") == 0) { pos_ += 4; out = "null"; return true; }
        const size_t numStart = pos_;
        double num = 0.0;
        if (!parseNumber(num)) return false;
        out.assign(s_.substr(numStart, pos_ - numStart));
        return true;
    }

    std::string_view s_;
    size_t pos_ = 0;
};

} // namespace detail

inline TierEvidence extractTierEvidence(std::string_view prompt, std::string_view gear = std::string_view()) {
    const std::string lower = detail::toLowerAscii(prompt);
    size_t gStart = 0;
    while (gStart < gear.size() && detail::isAsciiSpace(static_cast<unsigned char>(gear[gStart]))) ++gStart;
    size_t gEnd = gear.size();
    while (gEnd > gStart && detail::isAsciiSpace(static_cast<unsigned char>(gear[gEnd - 1]))) --gEnd;
    const std::string rawGear = detail::toLowerAscii(gear.substr(gStart, gEnd - gStart));

    const bool codeCue = detail::matchCodeCue(lower);
    const bool historyCue = detail::matchHistoryCue(lower);
    const bool globalCue = detail::matchGlobalCue(lower);
    const bool decisionCue = detail::matchDecisionCue(lower);

    static const std::unordered_map<std::string, std::string> kGearMap = {
        {"architecture_design", "architecture_design"},
        {"design", "architecture_design"},
        {"bug_investigation", "bug_investigation"},
        {"deep_audit", "bug_investigation"},
        {"debug", "bug_investigation"},
        {"code_edit", "code_edit"},
        {"surgical_edit", "code_edit"},
        {"surgical_fix", "code_edit"},
        {"deep_build", "code_edit"},
        {"implementation", "code_edit"},
        {"historical_recall", "historical_recall"},
        {"planning", "planning"},
        {"question_or_audit", "verification"},
        {"verification", "verification"},
        {"verify", "verification"},
        {"general", "general"},
        {"casual", "general"},
        {"pause_or_ack", "general"},
    };
    std::string canonicalGear;
    const auto git = kGearMap.find(rawGear);
    if (git != kGearMap.end()) {
        canonicalGear = git->second;
    } else {
        canonicalGear = detail::inferGearFromPrompt(lower, historyCue, decisionCue);
    }

    return TierEvidence{canonicalGear, codeCue, historyCue, globalCue, decisionCue};
}

// Pure in-memory JSON parser & DAG validator (directly fuzzable by libFuzzer).
inline bool parseCompiledTierCircuitJson(std::string_view body, CompiledTierCircuit& out) {
    out = CompiledTierCircuit{};
    if (body.empty() || body.size() > kMaxStateBytes) return false;
    detail::BoundedJsonReader reader(body);
    if (!reader.parseCircuit(out)) return false;

    if (out.schemaVersion != 1) return false;
    if (out.algorithmVersion != "categorical-mixture-dag-v1") return false;
    if (out.nodes.empty() || out.nodes.size() > kMaxNodes) return false;
    if (out.root >= out.nodes.size()) return false;
    if (out.domains.empty() || out.domains.size() > kMaxVariables) return false;

    // Validate domains: unique, non-empty category lists.
    std::set<std::string> allVars;
    for (const auto& kv : out.domains) {
        if (kv.first.empty() || kv.second.empty() || kv.second.size() > kMaxCategories) return false;
        std::set<std::string> uniq(kv.second.begin(), kv.second.end());
        if (uniq.size() != kv.second.size()) return false;
        allVars.insert(kv.first);
    }

    // Validate normalization, topological DAG, smoothness (Sum), decomposability (Product),
    // and full root variable coverage (matching Python context_controller_circuit.py).
    std::vector<std::set<std::string>> scopes(out.nodes.size());
    for (size_t i = 0; i < out.nodes.size(); ++i) {
        const auto& n = out.nodes[i];
        if (n.kind == CircuitNode::Kind::Categorical) {
            const auto dit = out.domains.find(n.variable);
            if (dit == out.domains.end() || dit->second.size() != n.probabilities.size() || n.probabilities.empty()) {
                return false;
            }
            double sum = 0.0;
            for (double p : n.probabilities) {
                if (!std::isfinite(p) || p < 0.0 || p > 1.0 + 1e-9) return false;
                sum += p;
            }
            if (std::abs(sum - 1.0) > 1e-9) return false;
            scopes[i].insert(n.variable);
        } else if (n.kind == CircuitNode::Kind::Product) {
            if (n.children.empty() || n.children.size() > kMaxRows + 1) return false;
            std::set<std::string> unionScope;
            for (uint32_t child : n.children) {
                if (child >= i) return false; // Strict topological DAG invariant
                for (const auto& v : scopes[child]) {
                    if (!unionScope.insert(v).second) return false; // Decomposability
                }
            }
            scopes[i] = std::move(unionScope);
        } else {
            if (n.children.empty() || n.children.size() > kMaxRows + 1 || n.children.size() != n.weights.size()) {
                return false;
            }
            double wsum = 0.0;
            for (size_t j = 0; j < n.children.size(); ++j) {
                if (n.children[j] >= i) return false;
                const double w = n.weights[j];
                if (!std::isfinite(w) || w < 0.0 || w > 1.0 + 1e-9) return false;
                wsum += w;
                if (j > 0 && scopes[n.children[j]] != scopes[n.children[0]]) {
                    return false; // Smoothness: all Sum children must share identical scope
                }
            }
            if (std::abs(wsum - 1.0) > 1e-9) return false;
            scopes[i] = scopes[n.children[0]];
        }
    }
    if (scopes[out.root] != allVars) return false;

    // Training identity & content-addressed SHA-256 version check (matches Python validate_circuit).
    if (out.trainingRows >= 0 && out.trainingRows != out.observedRows) return false;
    if (out.hasQualityQualified && out.qualityQualified) return false;
    if (!out.trainingQualification.empty()) {
        const std::string expectedQual =
            out.observedRows > 0 ? "empirical_rows_unqualified" : "untrained_uniform_prior";
        if (out.trainingQualification != expectedQual) return false;
    }
    if (!out.trainingSha256.empty() && !detail::isLowerHex64(out.trainingSha256)) return false;
    if (out.observedRows == 0 && out.smoothing >= 0.0 && out.smoothing <= 0.0) return false;

    if (!detail::isLowerHex64(out.version)) return false;
    if (!reader.canonicalizeObjectWithoutVersion(out.canonicalWithoutVersion)) return false;
    const bool hashOk = (detail::circuitSha256Hex(out.canonicalWithoutVersion) == out.version);
    // Release the transient canonical JSON buffer (up to 8 MiB) immediately after verification.
    out.canonicalWithoutVersion.clear();
    out.canonicalWithoutVersion.shrink_to_fit();
    if (!hashOk) return false;

    // Pre-index observed & target variables/categories once at parse time so
    // evaluateCircuitPosteriors runs with O(1) array indexing (zero maps/allocs per query).
    static constexpr const char* kObsVars[5] = {
        "intent_gear", "code_cue", "history_cue", "global_cue", "decision_cue"
    };
    static constexpr const char* kTargetVars[5] = {
        "need_core", "need_episodic_playbook", "need_archival_cold",
        "need_global_tier", "need_source_ast"
    };
    out.intentGearCatIdx.clear();
    if (const auto dit = out.domains.find("intent_gear"); dit != out.domains.end()) {
        out.intentGearCatIdx.reserve(dit->second.size() * 2 + 4);
        for (size_t c = 0; c < dit->second.size(); ++c) {
            out.intentGearCatIdx.emplace(dit->second[c], static_cast<int32_t>(c));
        }
    }
    for (size_t o = 1; o < 5; ++o) {
        out.yesCatIdx[o] = -1;
        out.noCatIdx[o] = -1;
        const auto dit = out.domains.find(kObsVars[o]);
        if (dit != out.domains.end()) {
            for (size_t c = 0; c < dit->second.size(); ++c) {
                if (dit->second[c] == "yes") out.yesCatIdx[o] = static_cast<int32_t>(c);
                else if (dit->second[c] == "no") out.noCatIdx[o] = static_cast<int32_t>(c);
            }
        }
    }
    out.hasAllTargets = true;
    for (size_t t = 0; t < 5; ++t) {
        out.targetHighCatIdx[t] = -1;
        out.targetCatCount[t] = 0;
        const auto dit = out.domains.find(kTargetVars[t]);
        if (dit == out.domains.end()) {
            out.hasAllTargets = false;
            continue;
        }
        out.targetCatCount[t] = dit->second.size();
        for (size_t c = 0; c < dit->second.size(); ++c) {
            if (dit->second[c] == "high") {
                out.targetHighCatIdx[t] = static_cast<int32_t>(c);
                break;
            }
        }
    }
    for (auto& node : out.nodes) {
        node.obsKind = -1;
        node.targetIdx = -1;
        if (node.kind != CircuitNode::Kind::Categorical) continue;
        for (int8_t o = 0; o < 5; ++o) {
            if (node.variable == kObsVars[o]) { node.obsKind = o; break; }
        }
        for (int8_t t = 0; t < 5; ++t) {
            if (node.variable == kTargetVars[t]) { node.targetIdx = t; break; }
        }
    }

    out.valid = true;
    return true;
}

inline bool evaluateCircuitPosteriors(
    const CompiledTierCircuit& circuit,
    const TierEvidence& ev,
    TierPosteriors& out
) {
    if (!circuit.valid) return false;

    std::array<int32_t, 5> obsCat = {-1, -1, -1, -1, -1};
    const auto git = circuit.intentGearCatIdx.find(ev.intentGear);
    obsCat[0] = (git == circuit.intentGearCatIdx.end()) ? -1 : git->second;
    obsCat[1] = ev.codeCue ? circuit.yesCatIdx[1] : circuit.noCatIdx[1];
    obsCat[2] = ev.historyCue ? circuit.yesCatIdx[2] : circuit.noCatIdx[2];
    obsCat[3] = ev.globalCue ? circuit.yesCatIdx[3] : circuit.noCatIdx[3];
    obsCat[4] = ev.decisionCue ? circuit.yesCatIdx[4] : circuit.noCatIdx[4];

    const size_t nNodes = circuit.nodes.size();
    std::vector<double> values(nNodes, 0.0);

    // Forward evaluation (exact match to Python _circuit_forward_values, O(1) indexed)
    for (size_t i = 0; i < nNodes; ++i) {
        const auto& node = circuit.nodes[i];
        if (node.kind == CircuitNode::Kind::Categorical) {
            if (node.obsKind < 0) {
                values[i] = 1.0;
            } else {
                const int32_t cIdx = obsCat[static_cast<size_t>(node.obsKind)];
                values[i] = (cIdx >= 0 && static_cast<size_t>(cIdx) < node.probabilities.size())
                    ? node.probabilities[static_cast<size_t>(cIdx)]
                    : 0.0;
            }
        } else if (node.kind == CircuitNode::Kind::Product) {
            double prod = 1.0;
            for (uint32_t child : node.children) prod *= values[child];
            values[i] = prod;
        } else {
            double acc = 0.0;
            for (size_t j = 0; j < node.children.size(); ++j) {
                acc += node.weights[j] * values[node.children[j]];
            }
            values[i] = acc;
        }
    }

    const double rootProb = values[circuit.root];
    if (!std::isfinite(rootProb) || rootProb <= 0.0) {
        // Match Python infer_tier_allocation impossible-evidence fallback exactly:
        // raw posteriors default to 0.5, then _blend_tier_posteriors applies priors/floors.
        out = TierPosteriors{};
        out.evidence = ev;
        out.loadedFromDisk = true;
        out.observedRows = circuit.observedRows;
        out.version = circuit.version;
        if (circuit.observedRows == 0) {
            out.needSourceAst = ev.codeCue ? 0.85 : 0.45;
            out.needEpisodicPlaybook = ev.decisionCue ? 0.72 : 0.50;
            out.needArchivalCold = ev.historyCue ? 0.80 : 0.12;
            out.needGlobalTier = ev.globalCue ? 0.78 : 0.15;
            out.needCore = ev.decisionCue ? 0.75 : 0.40;
        } else {
            out.needCore = 0.5;
            out.needEpisodicPlaybook = 0.5;
            out.needArchivalCold = ev.historyCue ? 0.60 : 0.5;
            out.needGlobalTier = ev.globalCue ? 0.55 : 0.5;
            out.needSourceAst = ev.codeCue ? 0.65 : 0.5;
        }
        return true;
    }

    if (!circuit.hasAllTargets) return false;

    // Reverse derivative pass (exact match to Python _circuit_reverse_totals, O(1) indexed)
    std::vector<double> deriv(nNodes, 0.0);
    deriv[circuit.root] = 1.0;

    std::array<std::array<double, kMaxCategories>, 5> totals{};

    for (size_t idx = nNodes; idx-- > 0;) {
        const double d = deriv[idx];
        if (d == 0.0) continue;
        const auto& node = circuit.nodes[idx];
        if (node.kind == CircuitNode::Kind::Categorical) {
            if (node.targetIdx >= 0) {
                const size_t t = static_cast<size_t>(node.targetIdx);
                const size_t lim = std::min(node.probabilities.size(), circuit.targetCatCount[t]);
                auto& acc = totals[t];
                for (size_t c = 0; c < lim; ++c) {
                    acc[c] += d * node.probabilities[c];
                }
            }
        } else if (node.kind == CircuitNode::Kind::Sum) {
            for (size_t j = 0; j < node.children.size(); ++j) {
                deriv[node.children[j]] += d * node.weights[j];
            }
        } else {
            size_t zeros = 0;
            double nonzeroProd = 1.0;
            for (uint32_t child : node.children) {
                if (values[child] == 0.0) ++zeros;
                else nonzeroProd *= values[child];
            }
            for (uint32_t child : node.children) {
                double factor = 0.0;
                if (zeros == 0) factor = nonzeroProd / values[child];
                else if (zeros == 1 && values[child] == 0.0) factor = nonzeroProd;
                deriv[child] += d * factor;
            }
        }
    }

    auto extractHigh = [&](size_t t, double& dst) -> bool {
        const size_t catCount = circuit.targetCatCount[t];
        const auto& vec = totals[t];
        double norm = 0.0;
        for (size_t c = 0; c < catCount; ++c) norm += vec[c];
        if (!std::isfinite(norm) || norm <= 0.0) return false;
        const int32_t hi = circuit.targetHighCatIdx[t];
        if (hi < 0 || static_cast<size_t>(hi) >= catCount) {
            dst = 0.5;
            return true;
        }
        const double raw = vec[static_cast<size_t>(hi)] / norm;
        dst = std::round(raw * 10000.0) / 10000.0;
        return true;
    };

    out = TierPosteriors{};
    out.evidence = ev;
    out.loadedFromDisk = true;
    out.observedRows = circuit.observedRows;
    out.version = circuit.version;

    if (!extractHigh(0, out.needCore) ||
        !extractHigh(1, out.needEpisodicPlaybook) ||
        !extractHigh(2, out.needArchivalCold) ||
        !extractHigh(3, out.needGlobalTier) ||
        !extractHigh(4, out.needSourceAst)) {
        return false;
    }

    // Match Python _blend_tier_posteriors exactly
    if (circuit.observedRows == 0) {
        out.needSourceAst = ev.codeCue ? 0.85 : 0.45;
        out.needEpisodicPlaybook = ev.decisionCue ? 0.72 : 0.50;
        out.needArchivalCold = ev.historyCue ? 0.80 : 0.12;
        out.needGlobalTier = ev.globalCue ? 0.78 : 0.15;
        out.needCore = ev.decisionCue ? 0.75 : 0.40;
    } else {
        if (ev.historyCue) out.needArchivalCold = std::max(out.needArchivalCold, 0.60);
        if (ev.globalCue) out.needGlobalTier = std::max(out.needGlobalTier, 0.55);
        if (ev.codeCue) out.needSourceAst = std::max(out.needSourceAst, 0.65);
    }
    return true;
}

inline std::shared_ptr<const CompiledTierCircuit> loadTierCircuitShared(
    const fs::path& repositoryRoot
) {
    static std::mutex cacheMu;
    static fs::path cachedPath;
    static fs::file_time_type cachedMtime{};
    static uintmax_t cachedSize = 0;
    static bool cachedValid = false;
    static std::shared_ptr<const CompiledTierCircuit> cachedCircuit;

    if (repositoryRoot.empty()) return nullptr;
    const fs::path circuitPath = repositoryRoot / ".agents" / "working" / "compiled-tier-circuit-v1.json";
    if (detail::isCircuitSymlink(circuitPath)) return nullptr;
    std::error_code ec;
    const fs::file_status st = fs::symlink_status(circuitPath, ec);
    if (ec || fs::is_symlink(st) || !fs::is_regular_file(st)) return nullptr;

    const auto mtime = fs::last_write_time(circuitPath, ec);
    if (ec) return nullptr;
    const uintmax_t fsize = fs::file_size(circuitPath, ec);
    if (ec || fsize == 0 || fsize > kMaxStateBytes) return nullptr;

    {
        std::lock_guard<std::mutex> lock(cacheMu);
        if (circuitPath == cachedPath && mtime == cachedMtime && fsize == cachedSize) {
            return cachedValid ? cachedCircuit : nullptr;
        }
    }

    auto fresh = std::make_shared<CompiledTierCircuit>();
    bool ok = false;
    std::ifstream in(circuitPath, std::ios::binary);
    if (in.is_open()) {
        std::string body(static_cast<size_t>(fsize), '\0');
        in.read(body.data(), static_cast<std::streamsize>(body.size()));
        const std::streamsize got = in.gcount();
        if (got > 0 && static_cast<uintmax_t>(got) <= kMaxStateBytes) {
            body.resize(static_cast<size_t>(got));
            if (parseCompiledTierCircuitJson(body, *fresh) && !fresh->repoScope.empty()) {
                // Fail-closed canonical scope check (separate error codes; never match two empty paths).
                std::error_code canonEc1;
                std::error_code canonEc2;
                const fs::path canonRepo = fs::weakly_canonical(repositoryRoot, canonEc1);
                const fs::path scopePath = fs::u8path(fresh->repoScope);
                const fs::path canonScope = fs::weakly_canonical(scopePath, canonEc2);
                const bool canonMatch = !canonEc1 && !canonEc2 && !canonRepo.empty() && !canonScope.empty() &&
                                        canonRepo == canonScope;
                const bool lexMatch = !repositoryRoot.empty() && !scopePath.empty() &&
                                      repositoryRoot.lexically_normal() == scopePath.lexically_normal();
                if (canonMatch || lexMatch) {
                    ok = true;
                }
            }
        }
    }

    std::shared_ptr<const CompiledTierCircuit> result = ok ? fresh : nullptr;
    {
        std::lock_guard<std::mutex> lock(cacheMu);
        cachedPath = circuitPath;
        cachedMtime = mtime;
        cachedSize = fsize;
        cachedValid = ok;
        cachedCircuit = result;
    }
    return result;
}

inline bool loadTierCircuitCached(const fs::path& repositoryRoot, CompiledTierCircuit& out) {
    const auto shared = loadTierCircuitShared(repositoryRoot);
    if (!shared) return false;
    out = *shared;
    return true;
}

inline TierPosteriors inferTierPosteriors(
    const fs::path& repositoryRoot,
    std::string_view prompt,
    std::string_view gear = std::string_view()
) {
    const TierEvidence ev = extractTierEvidence(prompt, gear);
    const auto circuit = loadTierCircuitShared(repositoryRoot);
    TierPosteriors out;
    if (circuit && evaluateCircuitPosteriors(*circuit, ev, out)) {
        return out;
    }
    // Neutral fallback matching Python observed_rows == 0 prior
    out.loadedFromDisk = false;
    out.observedRows = 0;
    out.evidence = ev;
    out.needSourceAst = ev.codeCue ? 0.85 : 0.45;
    out.needEpisodicPlaybook = ev.decisionCue ? 0.72 : 0.50;
    out.needArchivalCold = ev.historyCue ? 0.80 : 0.12;
    out.needGlobalTier = ev.globalCue ? 0.78 : 0.15;
    out.needCore = ev.decisionCue ? 0.75 : 0.40;
    return out;
}

} // namespace anisguard_circuit
