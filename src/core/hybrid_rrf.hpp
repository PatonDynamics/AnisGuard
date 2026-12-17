#pragma once
// AnisGuard C++17 Core Module: Fast Hybrid RRF Fusion + Unified Learning Priors
// Blends BM25 + HeLa Co-Activation + Zero-Allocation Structural Symbol Centrality
// + Owner-Reversible Unified Learning (.agents/working/unified-learning-v1.json).
// Uses O(N) top-K candidate bounding (K=256) so 3,000-char voice prompts stay < 5 ms.

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <string_view>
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

inline int rrfHexDigit(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return 10 + (c - 'a');
    if (c >= 'A' && c <= 'F') return 10 + (c - 'A');
    return -1;
}

inline bool rrfParseHex4(std::string_view body, size_t pos, uint32_t& outCode) {
    if (pos + 4 > body.size()) return false;
    uint32_t value = 0;
    for (size_t i = 0; i < 4; ++i) {
        const int d = rrfHexDigit(body[pos + i]);
        if (d < 0) return false;
        value = (value << 4) | static_cast<uint32_t>(d);
    }
    outCode = value;
    return true;
}

inline void rrfAppendUtf8(std::string& out, uint32_t cp) {
    if (cp <= 0x7FU) {
        out.push_back(static_cast<char>(cp));
    } else if (cp <= 0x7FFU) {
        out.push_back(static_cast<char>(0xC0U | ((cp >> 6) & 0x1FU)));
        out.push_back(static_cast<char>(0x80U | (cp & 0x3FU)));
    } else if (cp <= 0xFFFFU) {
        out.push_back(static_cast<char>(0xE0U | ((cp >> 12) & 0x0FU)));
        out.push_back(static_cast<char>(0x80U | ((cp >> 6) & 0x3FU)));
        out.push_back(static_cast<char>(0x80U | (cp & 0x3FU)));
    } else if (cp <= 0x10FFFFU) {
        out.push_back(static_cast<char>(0xF0U | ((cp >> 18) & 0x07U)));
        out.push_back(static_cast<char>(0x80U | ((cp >> 12) & 0x3FU)));
        out.push_back(static_cast<char>(0x80U | ((cp >> 6) & 0x3FU)));
        out.push_back(static_cast<char>(0x80U | (cp & 0x3FU)));
    }
}

// Bounded RFC-8259 JSON string decoder with full \uXXXX + UTF-16 surrogate pair parity.
inline bool decodeJsonStringLiteral(std::string_view body, size_t& pos, std::string* out) {
    if (pos >= body.size() || body[pos] != '"') return false;
    ++pos;
    if (out) out->clear();
    while (pos < body.size()) {
        const char c = body[pos++];
        if (c == '"') return true;
        if (c == '\\') {
            if (pos >= body.size()) return false;
            const char esc = body[pos++];
            switch (esc) {
                case '"': case '\\': case '/':
                    if (out) out->push_back(esc);
                    break;
                case 'b': if (out) out->push_back('\b'); break;
                case 'f': if (out) out->push_back('\f'); break;
                case 'n': if (out) out->push_back('\n'); break;
                case 'r': if (out) out->push_back('\r'); break;
                case 't': if (out) out->push_back('\t'); break;
                case 'u': {
                    uint32_t code = 0;
                    if (!rrfParseHex4(body, pos, code)) return false;
                    pos += 4;
                    if (code >= 0xD800U && code <= 0xDBFFU) {
                        if (pos + 6 > body.size() || body[pos] != '\\' || body[pos + 1] != 'u') {
                            return false;
                        }
                        uint32_t low = 0;
                        if (!rrfParseHex4(body, pos + 2, low) || low < 0xDC00U || low > 0xDFFFU) {
                            return false;
                        }
                        pos += 6;
                        code = 0x10000U + (((code - 0xD800U) << 10) | (low - 0xDC00U));
                    } else if (code >= 0xDC00U && code <= 0xDFFFU) {
                        return false;
                    }
                    if (out) rrfAppendUtf8(*out, code);
                    break;
                }
                default:
                    return false;
            }
        } else {
            if (static_cast<unsigned char>(c) < 0x20U) return false;
            if (out) out->push_back(c);
        }
    }
    return false;
}

// Depth-aware top-level JSON field locator: prevents nested keys inside "events"
// (which sort_keys=True places alphabetically before "path_boosts"/"pdgd_weights")
// from hijacking top-level fields.
inline size_t findTopLevelJsonKeyValueStart(std::string_view body, std::string_view key) {
    size_t pos = 0;
    auto skipWs = [&]() {
        while (pos < body.size() &&
               (body[pos] == ' ' || body[pos] == '\t' || body[pos] == '\r' || body[pos] == '\n')) {
            ++pos;
        }
    };
    auto skipString = [&](std::string* out) -> bool {
        return decodeJsonStringLiteral(body, pos, out);
    };
    auto skipValue = [&]() -> bool {
        skipWs();
        if (pos >= body.size()) return false;
        const char c = body[pos];
        if (c == '"') return skipString(nullptr);
        if (c == '{' || c == '[') {
            int depth = 0;
            bool inStr = false;
            while (pos < body.size()) {
                const char ch = body[pos++];
                if (inStr) {
                    if (ch == '\\') { if (pos < body.size()) ++pos; }
                    else if (ch == '"') inStr = false;
                } else {
                    if (ch == '"') inStr = true;
                    else if (ch == '{' || ch == '[') ++depth;
                    else if (ch == '}' || ch == ']') {
                        if (--depth == 0) return true;
                    }
                }
            }
            return false;
        }
        while (pos < body.size() && body[pos] != ',' && body[pos] != '}' &&
               body[pos] != ']' && body[pos] != ' ' && body[pos] != '\t' &&
               body[pos] != '\r' && body[pos] != '\n') {
            ++pos;
        }
        return true;
    };

    skipWs();
    if (pos >= body.size() || body[pos] != '{') return std::string_view::npos;
    ++pos;
    skipWs();
    if (pos < body.size() && body[pos] == '}') return std::string_view::npos;
    std::string curKey;
    while (pos < body.size()) {
        skipWs();
        if (!skipString(&curKey)) return std::string_view::npos;
        skipWs();
        if (pos >= body.size() || body[pos] != ':') return std::string_view::npos;
        ++pos;
        skipWs();
        if (curKey == key) return pos;
        if (!skipValue()) return std::string_view::npos;
        skipWs();
        if (pos < body.size() && body[pos] == ',') {
            ++pos;
            continue;
        }
        break;
    }
    return std::string_view::npos;
}

inline bool isUnifiedLearningSymlink(const fs::path& p) {
#ifdef _WIN32
    const DWORD attrs = ::GetFileAttributesW(p.wstring().c_str());
    return attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_REPARSE_POINT) != 0;
#else
    struct stat st{};
    return ::lstat(p.c_str(), &st) == 0 && S_ISLNK(st.st_mode);
#endif
}

struct UnifiedLearningSnapshot {
    bool valid = false;
    bool pdgdSchemaV1 = false;
    std::map<std::string, double> pathBoosts;
    bool hasPdgdWeights = false;
    std::array<double, 8> pdgdWeights = {0.38, 0.25, 0.15, 0.09, 0.08, 0.08, 0.07, 0.18};
    int pdgdUpdates = 0;
    double pdgdPriorStrength = 8.0;
    double helaCoeditFallback = 0.70;
};

inline int rrfParseNonNegInt(std::string_view body, const char* key) {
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

inline double rrfParseDoubleFromObj(
    std::string_view objView, const char* key, double defaultValue, double minVal, double maxVal
) {
    if (!key || objView.empty()) return defaultValue;
    const size_t valStart = findTopLevelJsonKeyValueStart(objView, key);
    if (valStart == std::string_view::npos || valStart >= objView.size()) return defaultValue;
    const size_t maxNumLen = std::min<size_t>(64, objView.size() - valStart);
    std::string numBuf(objView.substr(valStart, maxNumLen));
    char* endp = nullptr;
    const double v = std::strtod(numBuf.c_str(), &endp);
    if (endp == numBuf.c_str() || !std::isfinite(v)) return defaultValue;
    return std::max(minVal, std::min(maxVal, v));
}

inline double rrfParseMemoryFactorDouble(
    std::string_view body, const char* key, double defaultValue, double minVal, double maxVal
) {
    if (!key) return defaultValue;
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
                            return rrfParseDoubleFromObj(mfObj, key, defaultValue, minVal, maxVal);
                        }
                        break;
                    }
                }
            }
        }
    }
    return rrfParseDoubleFromObj(body, key, defaultValue, minVal, maxVal);
}

inline bool rrfParsePdgdWeights8(std::string_view body, std::array<double, 8>& out) {
    const size_t valStart = findTopLevelJsonKeyValueStart(body, "pdgd_weights");
    if (valStart == std::string_view::npos || valStart >= body.size() || body[valStart] != '[') return false;
    const size_t close = body.find(']', valStart);
    if (close == std::string_view::npos) return false;
    size_t count = 0;
    std::array<double, 8> parsed{};
    const char* p = body.data() + valStart + 1;
    const char* end = body.data() + close;
    while (p < end) {
        while (p < end && (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n' || *p == ',')) ++p;
        if (p >= end) break;
        char* next = nullptr;
        const double v = std::strtod(p, &next);
        if (next == p || !std::isfinite(v)) return false;
        if (count >= 8U) return false;
        parsed[count++] = std::max(0.01, std::min(1.25, v));
        p = next;
    }
    if (count != 8U) return false;
    out = parsed;
    return true;
}

// Single consolidated cache for .agents/working/unified-learning-v1.json shared by
// path_boosts (hybrid_rrf), PDGD weights (continuous_ranker), and hela_coedit_fallback (gem-core).
inline std::shared_ptr<const UnifiedLearningSnapshot> loadUnifiedLearningSnapshotShared(
    const fs::path& repositoryRoot
) {
    static std::mutex cacheMu;
    static fs::path cachedPath;
    static std::filesystem::file_time_type cachedMtime{};
    static uintmax_t cachedSize = 0;
    static std::shared_ptr<const UnifiedLearningSnapshot> cachedSnap;
    static const auto emptySnap = std::make_shared<const UnifiedLearningSnapshot>();
    if (repositoryRoot.empty()) return emptySnap;
    const fs::path statePath = repositoryRoot / ".agents" / "working" / "unified-learning-v1.json";
    if (isUnifiedLearningSymlink(statePath)) return emptySnap;
    std::error_code ec;
    const fs::file_status st = fs::symlink_status(statePath, ec);
    if (ec || fs::is_symlink(st) || !fs::is_regular_file(st)) return emptySnap;
    constexpr uintmax_t kMaxUnifiedBytes = 8ULL * 1024ULL * 1024ULL;
    const uintmax_t fsize = fs::file_size(statePath, ec);
    if (ec || fsize == 0 || fsize > kMaxUnifiedBytes) return emptySnap;
    const auto mtime = fs::last_write_time(statePath, ec);
    if (ec) return emptySnap;
    {
        std::lock_guard<std::mutex> lock(cacheMu);
        if (statePath == cachedPath && mtime == cachedMtime && fsize == cachedSize && cachedSnap) {
            return cachedSnap;
        }
    }
    auto fresh = std::make_shared<UnifiedLearningSnapshot>();
    std::ifstream in(statePath, std::ios::binary);
    if (!in) return emptySnap;
    std::string body(static_cast<size_t>(fsize), '\0');
    in.read(body.data(), static_cast<std::streamsize>(body.size()));
    const std::streamsize got = in.gcount();
    if (got <= 0) return emptySnap;
    body.resize(static_cast<size_t>(got));

    // Reject incompatible schema versions when explicitly present.
    long schemaVer = 1L;
    const size_t svPos = findTopLevelJsonKeyValueStart(body, "schema_version");
    if (svPos != std::string_view::npos) {
        char* endp = nullptr;
        schemaVer = std::strtol(body.c_str() + svPos, &endp, 10);
        if (endp == body.c_str() + svPos || (schemaVer != 1L && schemaVer != 2L)) {
            std::shared_ptr<const UnifiedLearningSnapshot> invalidResult = emptySnap;
            std::lock_guard<std::mutex> lock(cacheMu);
            cachedPath = statePath;
            cachedMtime = mtime;
            cachedSize = fsize;
            cachedSnap = invalidResult;
            return invalidResult;
        }
    }
    fresh->valid = true;
    fresh->pdgdSchemaV1 = (schemaVer == 1L);

    const size_t open = findTopLevelJsonKeyValueStart(body, "path_boosts");
    if (open != std::string_view::npos && open < body.size() && body[open] == '{') {
        size_t pos = open + 1;
        while (pos < body.size()) {
            while (pos < body.size() && (body[pos] == ' ' || body[pos] == '\t' || body[pos] == '\r' || body[pos] == '\n' || body[pos] == ',')) ++pos;
            if (pos >= body.size() || body[pos] == '}') break;
            std::string key;
            if (!decodeJsonStringLiteral(body, pos, &key)) break;
            while (pos < body.size() && (body[pos] == ' ' || body[pos] == '\t' || body[pos] == '\r' || body[pos] == '\n')) ++pos;
            if (pos >= body.size() || body[pos] != ':') break;
            ++pos;
            while (pos < body.size() && (body[pos] == ' ' || body[pos] == '\t' || body[pos] == '\r' || body[pos] == '\n')) ++pos;
            if (pos >= body.size()) break;
            const char* numStart = body.c_str() + pos;
            char* numEnd = nullptr;
            const double val = std::strtod(numStart, &numEnd);
            if (numEnd <= numStart) {
                if (body[pos] == '"') {
                    if (!decodeJsonStringLiteral(body, pos, nullptr)) break;
                } else {
                    while (pos < body.size() && body[pos] != ',' && body[pos] != '}') ++pos;
                }
                continue;
            }
            pos = static_cast<size_t>(numEnd - body.c_str());
            if (!key.empty() && key.size() <= 240 && std::isfinite(val) && val > 0.0) {
                fresh->pathBoosts[std::move(key)] = std::min(val, 0.35);
            }
        }
    }
    if (fresh->pdgdSchemaV1 && rrfParsePdgdWeights8(body, fresh->pdgdWeights)) {
        fresh->hasPdgdWeights = true;
        fresh->pdgdUpdates = rrfParseNonNegInt(body, "pdgd_updates");
        fresh->pdgdPriorStrength = rrfParseMemoryFactorDouble(body, "pdgd_prior_strength", 8.0, 1.0, 32.0);
    }
    fresh->helaCoeditFallback = rrfParseMemoryFactorDouble(body, "hela_coedit_fallback", 0.70, 0.20, 1.00);

    std::shared_ptr<const UnifiedLearningSnapshot> result = fresh;
    {
        std::lock_guard<std::mutex> lock(cacheMu);
        cachedPath = statePath;
        cachedMtime = mtime;
        cachedSize = fsize;
        cachedSnap = result;
    }
    return result;
}

inline std::shared_ptr<const std::map<std::string, double>> loadUnifiedPathBoostsShared(
    const fs::path& repositoryRoot
) {
    const auto snap = loadUnifiedLearningSnapshotShared(repositoryRoot);
    return std::shared_ptr<const std::map<std::string, double>>(snap, &snap->pathBoosts);
}

inline std::map<std::string, double> loadUnifiedPathBoosts(const fs::path& repositoryRoot) {
    const auto shared = loadUnifiedPathBoostsShared(repositoryRoot);
    return shared ? *shared : std::map<std::string, double>{};
}

inline double chunkSymbolCentralityScore(const Chunk& chunk) {
    // Zero-allocation string_view line scan (works for both materialized and compact snapshot chunks).
    const std::string_view text = chunk.text();
    size_t pos = 0;
    size_t scanned = 0;
    size_t decls = 0;
    while (pos < text.size() && scanned < 120) {
        const size_t nl = text.find('\n', pos);
        const size_t end = (nl == std::string_view::npos) ? text.size() : nl;
        std::string_view line = text.substr(pos, end - pos);
        pos = (nl == std::string_view::npos) ? text.size() : nl + 1;
        ++scanned;

        const size_t first = line.find_first_not_of(" \t\r");
        if (first == std::string_view::npos) continue;
        const std::string_view trimmed = line.substr(first);
        if (trimmed.rfind("def ", 0) == 0 || trimmed.rfind("class ", 0) == 0 ||
            trimmed.rfind("export ", 0) == 0 || trimmed.rfind("function ", 0) == 0 ||
            trimmed.rfind("struct ", 0) == 0 || trimmed.rfind("namespace ", 0) == 0 ||
            trimmed.rfind("async def ", 0) == 0 || trimmed.rfind("fn ", 0) == 0) {
            ++decls;
        }
    }
    return decls > 0 ? std::log1p(static_cast<double>(decls)) : 0.0;
}

inline void applyHybridRrfFusion(std::vector<RankedEvidence>& ranked,
                                 const IndexData& index,
                                 const fs::path& repositoryRoot) {
    if (ranked.size() < 2) return;
    constexpr double kRrfK = 60.0;
    constexpr size_t kMaxRrfPool = 256;
    const auto pathBoostsPtr = loadUnifiedPathBoostsShared(repositoryRoot);
    const auto& pathBoosts = *pathBoostsPtr;

    // Select only the top-K candidates in O(N) so multi-paragraph voice prompts
    // matching 20,000+ chunks never burn CPU scoring irrelevant tail documents.
    std::vector<size_t> pool(ranked.size());
    for (size_t i = 0; i < ranked.size(); ++i) pool[i] = i;
    auto finiteVal = [](double v) -> double {
        return std::isfinite(v) ? v : -1e300;
    };
    if (pool.size() > kMaxRrfPool) {
        std::nth_element(
            pool.begin(),
            pool.begin() + static_cast<std::ptrdiff_t>(kMaxRrfPool),
            pool.end(),
            [&](size_t a, size_t b) {
                const double sa = finiteVal(ranked[a].score) +
                    (std::isfinite(ranked[a].associationScore) ? ranked[a].associationScore : 0.0);
                const double sb = finiteVal(ranked[b].score) +
                    (std::isfinite(ranked[b].associationScore) ? ranked[b].associationScore : 0.0);
                if (sa != sb) return sa > sb;
                return ranked[a].docId < ranked[b].docId;
            }
        );
        pool.resize(kMaxRrfPool);
    }

    const size_t m = pool.size();
    std::vector<size_t> bm25Order(m);
    std::vector<size_t> helaOrder;
    std::vector<size_t> symbolOrder;
    std::vector<double> symbolScores(m, 0.0);
    double maxBaseScore = 0.0;

    for (size_t pos = 0; pos < m; ++pos) {
        const size_t idx = pool[pos];
        bm25Order[pos] = pos;
        if (std::isfinite(ranked[idx].score)) {
            maxBaseScore = std::max(maxBaseScore, ranked[idx].score);
        }
        if (std::isfinite(ranked[idx].associationScore) && ranked[idx].associationScore > 0.0) {
            helaOrder.push_back(pos);
        }
        if (ranked[idx].docId < index.chunks.size()) {
            const double sym = chunkSymbolCentralityScore(index.chunks[ranked[idx].docId]);
            symbolScores[pos] = sym;
            if (sym > 0.0) symbolOrder.push_back(pos);
        }
    }
    if (maxBaseScore <= 0.0) return;

    std::stable_sort(bm25Order.begin(), bm25Order.end(), [&](size_t a, size_t b) {
        return finiteVal(ranked[pool[a]].baseScore) > finiteVal(ranked[pool[b]].baseScore);
    });
    std::stable_sort(helaOrder.begin(), helaOrder.end(), [&](size_t a, size_t b) {
        return finiteVal(ranked[pool[a]].associationScore) > finiteVal(ranked[pool[b]].associationScore);
    });
    std::stable_sort(symbolOrder.begin(), symbolOrder.end(), [&](size_t a, size_t b) {
        return finiteVal(symbolScores[a]) > finiteVal(symbolScores[b]);
    });

    const char* rsEnv = std::getenv("ANISGUARD_RANK_SPACE_RRF");
    const bool useRankSpaceRrf = (
        rsEnv != nullptr &&
        (std::string_view(rsEnv) == "1" || std::string_view(rsEnv) == "on" ||
         std::string_view(rsEnv) == "true")
    );

    std::vector<double> rrfBonus(m, 0.0);
    if (useRankSpaceRrf) {
        // Scale-invariant rank-space RRF: 1 / (k + rank / d).
        // Rank-1 stays bounded near 1/k while weaker channels decay faster down the tail.
        for (size_t r = 0; r < bm25Order.size(); ++r) {
            rrfBonus[bm25Order[r]] += 1.0 / (kRrfK + (static_cast<double>(r + 1) / 1.60));
        }
        for (size_t r = 0; r < helaOrder.size(); ++r) {
            rrfBonus[helaOrder[r]] += 1.0 / (kRrfK + (static_cast<double>(r + 1) / 0.95));
        }
        for (size_t r = 0; r < symbolOrder.size(); ++r) {
            rrfBonus[symbolOrder[r]] += 1.0 / (kRrfK + (static_cast<double>(r + 1) / 0.45));
        }
    } else {
        for (size_t r = 0; r < bm25Order.size(); ++r) {
            rrfBonus[bm25Order[r]] += 0.55 / (kRrfK + static_cast<double>(r + 1));
        }
        for (size_t r = 0; r < helaOrder.size(); ++r) {
            rrfBonus[helaOrder[r]] += 0.30 / (kRrfK + static_cast<double>(r + 1));
        }
        for (size_t r = 0; r < symbolOrder.size(); ++r) {
            rrfBonus[symbolOrder[r]] += 0.15 / (kRrfK + static_cast<double>(r + 1));
        }
    }

    const double maxRrf = *std::max_element(rrfBonus.begin(), rrfBonus.end());
    if (maxRrf <= 0.0) return;
    std::string rootPrefix;
    if (!repositoryRoot.empty()) {
        rootPrefix = repositoryRoot.generic_string();
        if (!rootPrefix.empty() && rootPrefix.back() != '/') rootPrefix.push_back('/');
    }

    for (size_t pos = 0; pos < m; ++pos) {
        const size_t idx = pool[pos];
        if (ranked[idx].score <= 0.0) continue;
        double multiplier = 1.0 + 0.18 * (rrfBonus[pos] / maxRrf);
        if (!pathBoosts.empty() && ranked[idx].docId < index.chunks.size() && !rootPrefix.empty()) {
            const std::string& fp = index.chunks[ranked[idx].docId].filePath;
            std::string rel;
            if (fp.size() > rootPrefix.size() && fp.compare(0, rootPrefix.size(), rootPrefix) == 0) {
                rel = fp.substr(rootPrefix.size());
            } else {
                rel = fs::path(fp).lexically_relative(repositoryRoot).generic_string();
            }
            const auto hit = pathBoosts.find(rel);
            if (hit != pathBoosts.end()) multiplier += hit->second;
        }
        ranked[idx].score *= multiplier;
    }
}
