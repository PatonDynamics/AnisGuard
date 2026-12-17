#pragma once
// AnisGuard C++17 Core Module: FlyHash Expand-and-Sparsify WTA 1024-Bit Bitset Hashing
// Inspired by Dasgupta et al. (Science 2017) / Fly-LSH (MIT):
// Projects IDF-weighted tokens + char trigrams into M=1024 Kenyon-cell activations via
// deterministic sparse binary projections (8 per feature), subtracts mean, and keeps the
// top K=48 Winner-Take-All (WTA) bits (4.7% random floor; 128 bytes/code). Similarity
// uses 16x uint64_t bitwise AND + portable SWAR popcount (~45 ns/pair on non-AVX2 CPUs).

#include <algorithm>
#include <array>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <map>
#include <string>
#include <string_view>
#include <vector>

namespace anisguard_flyhash {

constexpr size_t kFlyDims = 1024;
constexpr size_t kFlyWords = 16;
constexpr size_t kFlyActiveBits = 48;
constexpr size_t kSparseProjectionsPerFeature = 8;
static_assert(kFlyDims == kFlyWords * 64, "kFlyDims must equal kFlyWords * 64");
static_assert((kFlyDims & (kFlyDims - 1)) == 0, "kFlyDims must be a power of two");
static_assert(kFlyActiveBits <= kFlyDims, "kFlyActiveBits must not exceed kFlyDims");

struct FlyCode {
    std::array<uint64_t, kFlyWords> bits{};
    bool empty = true;
};

inline uint32_t portablePopcount64(uint64_t x) {
    x = x - ((x >> 1) & 0x5555555555555555ULL);
    x = (x & 0x3333333333333333ULL) + ((x >> 2) & 0x3333333333333333ULL);
    x = (x + (x >> 4)) & 0x0F0F0F0F0F0F0F0FULL;
    return static_cast<uint32_t>((x * 0x0101010101010101ULL) >> 56);
}

inline uint64_t splitMix64(uint64_t x) {
    x += 0x9E3779B97F4A7C15ULL;
    x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9ULL;
    x = (x ^ (x >> 27)) * 0x94D049BB133111EBULL;
    return x ^ (x >> 31);
}

inline uint64_t fnv1a64(std::string_view s, uint64_t seed = 14695981039346656037ULL) {
    uint64_t h = seed;
    for (char raw : s) {
        h ^= static_cast<uint64_t>(static_cast<unsigned char>(raw));
        h *= 1099511628211ULL;
    }
    return h;
}

inline void accumulateSparseFeature(
    std::array<float, kFlyDims>& activations,
    uint64_t featureHash,
    float weight
) {
    uint64_t state = featureHash;
    for (size_t p = 0; p < kSparseProjectionsPerFeature; ++p) {
        state = splitMix64(state);
        const size_t cell = static_cast<size_t>(state & (kFlyDims - 1));
        activations[cell] += weight;
    }
}

inline FlyCode finalizeWtaCode(const std::array<float, kFlyDims>& activations, bool anySignal) {
    FlyCode code;
    if (!anySignal) return code;
    double mean = 0.0;
    for (float v : activations) {
        if (std::isfinite(v)) mean += static_cast<double>(v);
    }
    mean /= static_cast<double>(kFlyDims);
    std::array<std::pair<float, uint16_t>, kFlyDims> ranked{};
    for (uint16_t i = 0; i < kFlyDims; ++i) {
        const float clean = std::isfinite(activations[i]) ? activations[i] : 0.0f;
        ranked[i] = {static_cast<float>(static_cast<double>(clean) - mean), i};
    }
    std::nth_element(
        ranked.begin(),
        ranked.begin() + static_cast<std::ptrdiff_t>(kFlyActiveBits),
        ranked.end(),
        [](const auto& a, const auto& b) {
            if (a.first != b.first) return a.first > b.first;
            return a.second < b.second;
        }
    );
    for (size_t i = 0; i < kFlyActiveBits; ++i) {
        if (ranked[i].first <= 0.0f) continue;
        const uint16_t idx = ranked[i].second;
        code.bits[idx >> 6] |= (1ULL << (idx & 63U));
        code.empty = false;
    }
    return code;
}

template <typename IdfLookupFn>
inline FlyCode encodeTokensAndTrigramsWithLookup(
    const std::vector<std::string>& tokens,
    IdfLookupFn&& lookupIdf,
    std::string_view pathHint = std::string_view(),
    size_t maxTokens = 160
) {
    std::array<float, kFlyDims> activations{};
    bool anySignal = false;

    // Encode path components strongly (file identity & directory semantics).
    if (!pathHint.empty()) {
        std::string part;
        for (size_t i = 0; i <= pathHint.size(); ++i) {
            const unsigned char c = i < pathHint.size() ? static_cast<unsigned char>(pathHint[i]) : '/';
            if (std::isalnum(c)) {
                part += static_cast<char>(std::tolower(c));
            } else if (part.size() >= 3) {
                accumulateSparseFeature(activations, fnv1a64(part, 0xA5A5A5A512345678ULL), 2.2f);
                if (part.size() >= 4) {
                    for (size_t g = 0; g + 3 <= part.size() && g < 16; ++g) {
                        accumulateSparseFeature(
                            activations,
                            fnv1a64(std::string_view(part.data() + g, 3), 0x3C6EF372FE94F82BULL),
                            0.45f
                        );
                    }
                }
                anySignal = true;
                part.clear();
            } else {
                part.clear();
            }
        }
    }

    const size_t limit = std::min(tokens.size(), maxTokens);
    for (size_t i = 0; i < limit; ++i) {
        const std::string& tok = tokens[i];
        if (tok.size() < 2) continue;
        float w = 1.0f;
        const double idf = lookupIdf(tok);
        if (idf > 0.0) {
            w = static_cast<float>(std::min(6.0, idf));
        }
        accumulateSparseFeature(activations, fnv1a64(tok), w);
        // Add character trigrams for morphological & dictation-typo resilience.
        if (tok.size() >= 4) {
            const float triW = w * 0.25f;
            for (size_t g = 0; g + 3 <= tok.size() && g < 12; ++g) {
                accumulateSparseFeature(
                    activations,
                    fnv1a64(std::string_view(tok.data() + g, 3), 0x3C6EF372FE94F82BULL),
                    triW
                );
            }
        }
        anySignal = true;
    }

    return finalizeWtaCode(activations, anySignal);
}

inline FlyCode encodeTokensAndTrigrams(
    const std::vector<std::string>& tokens,
    const std::map<std::string, double>& idfMap,
    std::string_view pathHint = std::string_view(),
    size_t maxTokens = 160
) {
    return encodeTokensAndTrigramsWithLookup(
        tokens,
        [&](const std::string& tok) -> double {
            const auto it = idfMap.find(tok);
            return (it != idfMap.end()) ? it->second : 0.0;
        },
        pathHint,
        maxTokens
    );
}

inline double flySimilarity(const FlyCode& a, const FlyCode& b) {
    if (a.empty || b.empty) return 0.0;
    uint32_t overlap = 0;
    for (size_t w = 0; w < kFlyWords; ++w) {
        overlap += portablePopcount64(a.bits[w] & b.bits[w]);
    }
    return static_cast<double>(overlap) / static_cast<double>(kFlyActiveBits);
}

// Extract up to the last 3 path segments ("parent2/parent1/basename") so persisted
// FlyHash codes are deterministic and independent of the absolute repository root.
inline std::string_view compactPathHint(std::string_view fullPath) {
    if (fullPath.empty()) return fullPath;
    size_t slashes = 0;
    for (size_t i = fullPath.size(); i > 0; --i) {
        const char c = fullPath[i - 1];
        if (c == '/' || c == '\\') {
            if (++slashes == 3) {
                return fullPath.substr(i);
            }
        }
    }
    return fullPath;
}

// Compact lossless Base64 serialization of 128-byte (1024-bit) FlyCode for index.bin [FLYHASH_V1].
inline std::string encodeFlyCodeBase64(const FlyCode& code) {
    if (code.empty) return "-";
    static constexpr char kB64[] =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    uint8_t raw[kFlyWords * 8];
    for (size_t w = 0; w < kFlyWords; ++w) {
        const uint64_t v = code.bits[w];
        for (size_t b = 0; b < 8; ++b) {
            raw[w * 8 + b] = static_cast<uint8_t>((v >> (b * 8)) & 0xFFU);
        }
    }
    constexpr size_t kLen = sizeof(raw);
    std::string out;
    out.reserve(((kLen + 2) / 3) * 4);
    for (size_t i = 0; i < kLen; i += 3) {
        const uint32_t b0 = raw[i];
        const uint32_t b1 = (i + 1 < kLen) ? raw[i + 1] : 0U;
        const uint32_t b2 = (i + 2 < kLen) ? raw[i + 2] : 0U;
        const uint32_t triple = (b0 << 16) | (b1 << 8) | b2;
        out.push_back(kB64[(triple >> 18) & 0x3FU]);
        out.push_back(kB64[(triple >> 12) & 0x3FU]);
        out.push_back((i + 1 < kLen) ? kB64[(triple >> 6) & 0x3FU] : '=');
        out.push_back((i + 2 < kLen) ? kB64[triple & 0x3FU] : '=');
    }
    return out;
}

inline bool decodeFlyCodeBase64(std::string_view encoded, FlyCode& out) {
    out = FlyCode{};
    if (encoded == "-") {
        out.empty = true;
        return true;
    }
    constexpr size_t kRawLen = kFlyWords * 8;
    constexpr size_t kExpectedChars = ((kRawLen + 2) / 3) * 4;
    if (encoded.size() != kExpectedChars) return false;
    auto valOf = [](unsigned char c) -> int {
        if (c >= 'A' && c <= 'Z') return c - 'A';
        if (c >= 'a' && c <= 'z') return 26 + (c - 'a');
        if (c >= '0' && c <= '9') return 52 + (c - '0');
        if (c == '+') return 62;
        if (c == '/') return 63;
        return -1;
    };
    uint8_t raw[kRawLen]{};
    size_t outPos = 0;
    for (size_t i = 0; i < encoded.size(); i += 4) {
        const int v0 = valOf(static_cast<unsigned char>(encoded[i]));
        const int v1 = valOf(static_cast<unsigned char>(encoded[i + 1]));
        const bool pad2 = (encoded[i + 2] == '=');
        const bool pad3 = (encoded[i + 3] == '=');
        const int v2 = pad2 ? 0 : valOf(static_cast<unsigned char>(encoded[i + 2]));
        const int v3 = pad3 ? 0 : valOf(static_cast<unsigned char>(encoded[i + 3]));
        if (v0 < 0 || v1 < 0 || (!pad2 && v2 < 0) || (!pad3 && v3 < 0)) return false;
        const uint32_t triple = (static_cast<uint32_t>(v0) << 18) |
                                (static_cast<uint32_t>(v1) << 12) |
                                (static_cast<uint32_t>(v2) << 6) |
                                static_cast<uint32_t>(v3);
        if (outPos < kRawLen) raw[outPos++] = static_cast<uint8_t>((triple >> 16) & 0xFFU);
        if (!pad2 && outPos < kRawLen) raw[outPos++] = static_cast<uint8_t>((triple >> 8) & 0xFFU);
        if (!pad3 && outPos < kRawLen) raw[outPos++] = static_cast<uint8_t>(triple & 0xFFU);
    }
    if (outPos != kRawLen) return false;
    bool anyBit = false;
    for (size_t w = 0; w < kFlyWords; ++w) {
        uint64_t v = 0;
        for (size_t b = 0; b < 8; ++b) {
            v |= (static_cast<uint64_t>(raw[w * 8 + b]) << (b * 8));
        }
        out.bits[w] = v;
        if (v != 0) anyBit = true;
    }
    out.empty = !anyBit;
    return true;
}

} // namespace anisguard_flyhash
