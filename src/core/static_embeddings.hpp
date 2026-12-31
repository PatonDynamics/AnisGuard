#pragma once
// AnisGuard C++17 Core Module: Zero-Daemon Static Semantic Embeddings (AGM2V01 + AGSEM01)
//
// Provides portable, pure-scalar C++17 static wordpiece semantic embeddings
// (quantized INT8 Model2Vec tables such as MIT-licensed potion-base-8M) with:
//   - Zero resident daemon, zero vector DB, zero AVX2/FMA/BMI2 requirement
//   - Strict bounds-validated read-only POSIX mmap() / Windows MapViewOfFile()
//   - Code-aware WordPiece tokenizer (camelCase + snake_case + ##subword)
//   - Optional sibling per-chunk INT8 sidecar (<indexPath>.agsem, AGSEM01) bound
//     strictly to index.bin's (size, mtime_ns, fingerprint) + model SHA-256
//   - Graceful zero-overhead fallback when no AGM2V01 model file is installed.

#include <algorithm>
#include <array>
#include <atomic>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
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
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace anisguard_sem {

namespace fs = std::filesystem;

constexpr char kModelMagic[8] = {'A', 'G', 'M', '2', 'V', '0', '1', '\0'};
constexpr uint32_t kModelVersion = 1U;
constexpr char kSidecarMagic[8] = {'A', 'G', 'S', 'E', 'M', '0', '1', '\0'};
constexpr uint32_t kSidecarVersion = 1U;

constexpr uint32_t kMinDim = 16U;
constexpr uint32_t kMaxDim = 512U;
constexpr uint32_t kMaxVocab = 500000U;
constexpr uint64_t kMaxModelBytes = 256ULL * 1024ULL * 1024ULL;
constexpr uint64_t kMaxSidecarBytes = 1024ULL * 1024ULL * 1024ULL;

struct M2vHeader {
    char magic[8];
    uint32_t version;
    uint32_t flags;
    uint64_t fileTotalBytes;
    uint32_t vocabSize;
    uint32_t numEntries;
    uint32_t dim;
    uint32_t unkId;
    uint32_t padId;
    uint32_t reserved0;
    uint64_t entriesOffset;
    uint64_t scalesOffset;
    uint64_t weightsOffset;
    uint64_t stringPoolOffset;
    uint64_t stringPoolBytes;
    uint8_t modelSha256[32];
    uint8_t reserved[8];
};

struct M2vVocabRec {
    uint32_t strOff;
    uint32_t strLen;
    uint32_t tokenId;
    uint32_t tokenFlags;
};

struct AgsemHeader {
    char magic[8];
    uint32_t version;
    uint32_t dim;
    uint64_t fileTotalBytes;
    uint64_t srcSize;
    int64_t srcMtimeNs;
    uint64_t srcFingerprint;
    uint32_t numChunks;
    uint32_t recordStride;
    uint64_t recordsOffset;
    uint8_t modelSha256[32];
    uint8_t reserved[32];
};

static_assert(sizeof(M2vHeader) == 128, "Unexpected M2vHeader size");
static_assert(sizeof(M2vVocabRec) == 16, "Unexpected M2vVocabRec size");
static_assert(sizeof(AgsemHeader) == 128, "Unexpected AgsemHeader size");

struct QuantizedVec {
    float scale = 0.0f;
    uint16_t dim = 0;
    uint8_t valid = 0;
    uint8_t pad = 0;
    std::array<int8_t, kMaxDim> q{};
};

inline bool semanticModeDisabledByEnv() {
    const char* raw = std::getenv("ANISGUARD_SEMANTIC_EMBED");
    if (!raw || !*raw) return false;
    std::string v(raw);
    std::transform(v.begin(), v.end(), v.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return v == "0" || v == "false" || v == "off" || v == "no" || v == "disabled";
}

inline std::string resolveDefaultModelPath() {
    const char* explicitPath = std::getenv("ANISGUARD_SEMANTIC_MODEL_PATH");
    if (explicitPath && *explicitPath) {
        return std::string(explicitPath);
    }
#ifdef _WIN32
    const char* home = std::getenv("USERPROFILE");
    if (!home || !*home) home = std::getenv("HOME");
#else
    const char* home = std::getenv("HOME");
    if (!home || !*home) home = std::getenv("USERPROFILE");
#endif
    if (!home || !*home) return "";
    return (fs::path(home) / ".anisguard" / "models" / "potion-base-8M-int8.agm2v").string();
}

inline fs::path semanticSidecarPathForIndex(const fs::path& indexPath) {
    return fs::path(indexPath.string() + ".agsem");
}

inline bool rangeValid(uint64_t off, uint64_t len, uint64_t total) {
    return off <= total && len <= total - off;
}

inline bool rangesDisjoint(uint64_t aOff, uint64_t aLen, uint64_t bOff, uint64_t bLen) {
    if (aLen == 0 || bLen == 0) return true;
    return (aOff + aLen <= bOff) || (bOff + bLen <= aOff);
}

inline std::string hexSha256(const uint8_t sha[32]) {
    static const char* kHex = "0123456789abcdef";
    std::string out(64, '0');
    for (size_t i = 0; i < 32; ++i) {
        out[i * 2] = kHex[(sha[i] >> 4) & 0xF];
        out[i * 2 + 1] = kHex[sha[i] & 0xF];
    }
    return out;
}

// Portable RAII read-only memory mapping shared by AGM2V01 and AGSEM01.
class ReadOnlyMappedBlob {
public:
    ReadOnlyMappedBlob() = default;
    ReadOnlyMappedBlob(const ReadOnlyMappedBlob&) = delete;
    ReadOnlyMappedBlob& operator=(const ReadOnlyMappedBlob&) = delete;
    ~ReadOnlyMappedBlob() { close(); }

    bool mapFile(const fs::path& path, uint64_t maxBytes) {
        close();
#ifdef _WIN32
        const std::wstring wpath = path.wstring();
        DWORD attrs = GetFileAttributesW(wpath.c_str());
        if (attrs == INVALID_FILE_ATTRIBUTES || (attrs & FILE_ATTRIBUTE_REPARSE_POINT) ||
            (attrs & FILE_ATTRIBUTE_DIRECTORY)) {
            return false;
        }
        HANDLE fh = CreateFileW(wpath.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr,
                                OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
        if (fh == INVALID_HANDLE_VALUE) return false;
        LARGE_INTEGER sz{};
        if (!GetFileSizeEx(fh, &sz) || sz.QuadPart <= 0 ||
            static_cast<uint64_t>(sz.QuadPart) > maxBytes) {
            CloseHandle(fh);
            return false;
        }
        HANDLE mh = CreateFileMappingW(fh, nullptr, PAGE_READONLY, 0, 0, nullptr);
        if (!mh) {
            CloseHandle(fh);
            return false;
        }
        void* view = MapViewOfFile(mh, FILE_MAP_READ, 0, 0, 0);
        if (!view) {
            CloseHandle(mh);
            CloseHandle(fh);
            return false;
        }
        fileHandle_ = fh;
        mapHandle_ = mh;
        base_ = static_cast<const uint8_t*>(view);
        size_ = static_cast<size_t>(sz.QuadPart);
        owned_ = true;
        return true;
#else
        int flags = O_RDONLY;
#ifdef O_NOFOLLOW
        flags |= O_NOFOLLOW;
#endif
        int fd = ::open(path.c_str(), flags);
        if (fd < 0) return false;
        struct stat st{};
        if (::fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_size <= 0 ||
            static_cast<uint64_t>(st.st_size) > maxBytes) {
            ::close(fd);
            return false;
        }
        void* mapped = ::mmap(nullptr, static_cast<size_t>(st.st_size),
                              PROT_READ, MAP_PRIVATE, fd, 0);
        ::close(fd);
        if (mapped == MAP_FAILED) return false;
        base_ = static_cast<const uint8_t*>(mapped);
        size_ = static_cast<size_t>(st.st_size);
        owned_ = true;
        return true;
#endif
    }

    void bindUnowned(const uint8_t* ptr, size_t len) {
        close();
        base_ = ptr;
        size_ = len;
        owned_ = false;
    }

    void close() {
        if (owned_ && base_) {
#ifdef _WIN32
            UnmapViewOfFile(base_);
            if (mapHandle_) CloseHandle(mapHandle_);
            if (fileHandle_ && fileHandle_ != INVALID_HANDLE_VALUE) CloseHandle(fileHandle_);
            mapHandle_ = nullptr;
            fileHandle_ = nullptr;
#else
            ::munmap(const_cast<uint8_t*>(base_), size_);
#endif
        }
        base_ = nullptr;
        size_ = 0;
        owned_ = false;
    }

    const uint8_t* data() const { return base_; }
    size_t size() const { return size_; }

private:
    const uint8_t* base_ = nullptr;
    size_t size_ = 0;
    bool owned_ = false;
#ifdef _WIN32
    HANDLE fileHandle_ = nullptr;
    HANDLE mapHandle_ = nullptr;
#endif
};

class StaticEmbeddingModel {
public:
    StaticEmbeddingModel() = default;
    StaticEmbeddingModel(const StaticEmbeddingModel&) = delete;
    StaticEmbeddingModel& operator=(const StaticEmbeddingModel&) = delete;

    bool openFile(const fs::path& path) {
        close();
        if (!blob_.mapFile(path, kMaxModelBytes)) return false;
        if (!validateMapped()) {
            close();
            return false;
        }
        path_ = path.string();
        return true;
    }

    bool openFromUnownedBuffer(const uint8_t* data, size_t size) {
        close();
        if (!data || size < sizeof(M2vHeader) || size > kMaxModelBytes) return false;
        blob_.bindUnowned(data, size);
        if (!validateMapped()) {
            close();
            return false;
        }
        return true;
    }

    void close() {
        blob_.close();
        valid_ = false;
        hdr_ = M2vHeader{};
        path_.clear();
    }

    bool valid() const { return valid_; }
    uint32_t dim() const { return hdr_.dim; }
    uint32_t vocabSize() const { return hdr_.vocabSize; }
    uint32_t numEntries() const { return hdr_.numEntries; }
    const uint8_t* modelSha256() const { return hdr_.modelSha256; }
    std::string modelSha256Hex() const { return hexSha256(hdr_.modelSha256); }
    const std::string& modelPath() const { return path_; }

    // Binary search sorted UTF-8 token table; returns true if matched.
    bool lookupToken(std::string_view token, uint32_t& outTokenId, uint32_t& outFlags) const {
        if (!valid_ || token.empty()) return false;
        uint32_t lo = 0;
        uint32_t hi = hdr_.numEntries;
        while (lo < hi) {
            const uint32_t mid = lo + (hi - lo) / 2U;
            const M2vVocabRec rec = readVocabRec(mid);
            const std::string_view cand = tokenText(rec);
            if (cand < token) {
                lo = mid + 1U;
            } else {
                hi = mid;
            }
        }
        if (lo < hdr_.numEntries) {
            const M2vVocabRec rec = readVocabRec(lo);
            if (tokenText(rec) == token) {
                outTokenId = rec.tokenId;
                outFlags = rec.tokenFlags;
                return true;
            }
        }
        return false;
    }

    // Encode text into a unit-normalized INT8 QuantizedVec using code-aware WordPiece.
    QuantizedVec encodeText(std::string_view text, size_t maxChars = 2400, size_t maxTokens = 160) const {
        QuantizedVec out;
        if (!valid_ || text.empty()) return out;
        const uint32_t d = hdr_.dim;
        std::array<float, kMaxDim> acc{};
        size_t matchedTokens = 0;

        auto addTokenId = [&](uint32_t tid, uint32_t tflags) {
            if ((tflags & 1U) != 0U || tid == hdr_.unkId || tid == hdr_.padId || tid >= hdr_.vocabSize) {
                return;
            }
            const float sc = readScale(tid);
            if (sc <= 0.0f) return;
            const int8_t* row = weightRowPtr(tid);
            for (uint32_t j = 0; j < d; ++j) {
                acc[j] += sc * static_cast<float>(row[j]);
            }
            ++matchedTokens;
        };

        auto emitWordPiece = [&](const std::string& word) {
            if (word.empty() || word.size() > 64 || matchedTokens >= maxTokens) return;
            // Skip pure numeric literals (line numbers, timestamps, hex noise).
            bool hasAlpha = false;
            for (unsigned char wc : word) {
                if ((wc >= 'a' && wc <= 'z') || wc >= 0x80U) {
                    hasAlpha = true;
                    break;
                }
            }
            if (!hasAlpha) return;
            uint32_t tid = 0, tflags = 0;
            if (lookupToken(word, tid, tflags)) {
                addTokenId(tid, tflags);
                return;
            }
            // Greedy longest-match WordPiece with "##" continuing prefix (UTF-8 boundary safe).
            size_t pos = 0;
            std::string piece;
            piece.reserve(word.size() + 2);
            while (pos < word.size() && matchedTokens < maxTokens) {
                size_t end = word.size();
                bool found = false;
                uint32_t bestId = 0, bestFlags = 0;
                while (end > pos) {
                    piece.clear();
                    if (pos > 0) piece.append("##");
                    piece.append(word, pos, end - pos);
                    if (lookupToken(piece, bestId, bestFlags)) {
                        found = true;
                        break;
                    }
                    --end;
                    // Back up past UTF-8 continuation bytes (10xxxxxx) so we never split mid-codepoint.
                    while (end > pos && (static_cast<unsigned char>(word[end]) & 0xC0U) == 0x80U) {
                        --end;
                    }
                }
                if (!found) {
                    break;
                }
                addTokenId(bestId, bestFlags);
                pos = end;
            }
        };

        // Pre-tokenize a slice: split on whitespace, ASCII punctuation, and camelCase/acronym transitions.
        auto scanSlice = [&](std::string_view slice) {
            std::string cur;
            cur.reserve(64);
            auto flushWord = [&]() {
                if (!cur.empty()) {
                    emitWordPiece(cur);
                    cur.clear();
                }
            };
            const size_t n = slice.size();
            for (size_t i = 0; i < n && matchedTokens < maxTokens; ++i) {
                const unsigned char c = static_cast<unsigned char>(slice[i]);
                if (c < 0x80U) {
                    if (std::isalnum(c)) {
                        const bool isUpper = (std::isupper(c) != 0);
                        const bool prevLower = (i > 0 && std::islower(static_cast<unsigned char>(slice[i - 1])));
                        const bool prevUpper = (i > 0 && std::isupper(static_cast<unsigned char>(slice[i - 1])));
                        const bool nextLower = (i + 1 < n && std::islower(static_cast<unsigned char>(slice[i + 1])));
                        // Split both lower->Upper (camelCase) and Acronym->Word (HTTPServer -> http + server).
                        if (!cur.empty() && isUpper && (prevLower || (prevUpper && nextLower))) {
                            flushWord();
                        }
                        cur.push_back(static_cast<char>(std::tolower(c)));
                    } else {
                        flushWord();
                    }
                } else {
                    cur.push_back(static_cast<char>(c));
                }
            }
            flushWord();
        };

        if (text.size() <= maxChars) {
            scanSlice(text);
        } else {
            // Head + tail sampling so long prompts & stack traces preserve both framing and final exception.
            const size_t headLen = maxChars / 2;
            const size_t tailLen = maxChars - headLen;
            scanSlice(text.substr(0, headLen));
            if (matchedTokens < maxTokens) {
                scanSlice(text.substr(text.size() - tailLen, tailLen));
            }
        }

        if (matchedTokens == 0) return out;
        double normSq = 0.0;
        for (uint32_t j = 0; j < d; ++j) {
            normSq += static_cast<double>(acc[j]) * static_cast<double>(acc[j]);
        }
        if (!std::isfinite(normSq) || normSq < 1e-12) return out;
        const float invNorm = static_cast<float>(1.0 / std::sqrt(normSq));
        float maxAbs = 0.0f;
        for (uint32_t j = 0; j < d; ++j) {
            acc[j] *= invNorm;
            const float a = std::fabs(acc[j]);
            if (a > maxAbs) maxAbs = a;
        }
        if (maxAbs < 1e-9f) return out;
        const float qScale = maxAbs / 127.0f;
        const float invScale = 127.0f / maxAbs;
        out.scale = qScale;
        out.dim = static_cast<uint16_t>(d);
        out.valid = 1;
        for (uint32_t j = 0; j < d; ++j) {
            const int qv = static_cast<int>(std::lround(acc[j] * invScale));
            out.q[j] = static_cast<int8_t>(std::max(-127, std::min(127, qv)));
        }
        return out;
    }

    static inline float cosineSimilarity(const QuantizedVec& a, const QuantizedVec& b) {
        if (!a.valid || !b.valid || a.dim == 0 || a.dim != b.dim) return 0.0f;
        int32_t dot = 0;
        const uint32_t d = a.dim;
        for (uint32_t j = 0; j < d; ++j) {
            dot += static_cast<int32_t>(a.q[j]) * static_cast<int32_t>(b.q[j]);
        }
        const float sim = static_cast<float>(dot) * a.scale * b.scale;
        return std::max(-1.0f, std::min(1.0f, sim));
    }

    static inline float cosineWithRawRecord(
        const QuantizedVec& qv,
        const int8_t* docQ,
        float docScale,
        uint32_t dim
    ) {
        if (!qv.valid || !docQ || docScale <= 0.0f || qv.dim != dim) return 0.0f;
        int32_t dot = 0;
        for (uint32_t j = 0; j < dim; ++j) {
            dot += static_cast<int32_t>(qv.q[j]) * static_cast<int32_t>(docQ[j]);
        }
        const float sim = static_cast<float>(dot) * qv.scale * docScale;
        return std::max(-1.0f, std::min(1.0f, sim));
    }

private:
    M2vVocabRec readVocabRec(uint32_t idx) const {
        M2vVocabRec rec{};
        std::memcpy(&rec, blob_.data() + hdr_.entriesOffset + static_cast<size_t>(idx) * sizeof(M2vVocabRec),
                    sizeof(M2vVocabRec));
        return rec;
    }

    std::string_view tokenText(const M2vVocabRec& rec) const {
        return std::string_view(
            reinterpret_cast<const char*>(blob_.data() + hdr_.stringPoolOffset + rec.strOff),
            rec.strLen
        );
    }

    float readScale(uint32_t tokenId) const {
        float sc = 0.0f;
        std::memcpy(&sc, blob_.data() + hdr_.scalesOffset + static_cast<size_t>(tokenId) * sizeof(float),
                    sizeof(float));
        return sc;
    }

    const int8_t* weightRowPtr(uint32_t tokenId) const {
        return reinterpret_cast<const int8_t*>(
            blob_.data() + hdr_.weightsOffset + static_cast<size_t>(tokenId) * hdr_.dim
        );
    }

    bool validateMapped() {
        const size_t total = blob_.size();
        if (total < sizeof(M2vHeader)) return false;
        std::memcpy(&hdr_, blob_.data(), sizeof(M2vHeader));
        if (std::memcmp(hdr_.magic, kModelMagic, 8) != 0) return false;
        if (hdr_.version != kModelVersion) return false;
        if (hdr_.fileTotalBytes != static_cast<uint64_t>(total)) return false;
        if (hdr_.dim < kMinDim || hdr_.dim > kMaxDim) return false;
        if (hdr_.vocabSize == 0 || hdr_.vocabSize > kMaxVocab) return false;
        if (hdr_.numEntries == 0 || hdr_.numEntries > kMaxVocab * 2U) return false;

        const uint64_t entriesBytes = static_cast<uint64_t>(hdr_.numEntries) * sizeof(M2vVocabRec);
        const uint64_t scalesBytes = static_cast<uint64_t>(hdr_.vocabSize) * sizeof(float);
        const uint64_t weightsBytes = static_cast<uint64_t>(hdr_.vocabSize) * hdr_.dim;
        const uint64_t strBytes = hdr_.stringPoolBytes;

        if ((hdr_.entriesOffset % 8U) != 0 || (hdr_.scalesOffset % 8U) != 0 ||
            (hdr_.weightsOffset % 8U) != 0 || (hdr_.stringPoolOffset % 8U) != 0) {
            return false;
        }
        if (hdr_.entriesOffset < sizeof(M2vHeader) || hdr_.scalesOffset < sizeof(M2vHeader) ||
            hdr_.weightsOffset < sizeof(M2vHeader) || hdr_.stringPoolOffset < sizeof(M2vHeader)) {
            return false;
        }
        if (!rangeValid(hdr_.entriesOffset, entriesBytes, total) ||
            !rangeValid(hdr_.scalesOffset, scalesBytes, total) ||
            !rangeValid(hdr_.weightsOffset, weightsBytes, total) ||
            !rangeValid(hdr_.stringPoolOffset, strBytes, total)) {
            return false;
        }
        const uint64_t offs[4] = {hdr_.entriesOffset, hdr_.scalesOffset, hdr_.weightsOffset, hdr_.stringPoolOffset};
        const uint64_t lens[4] = {entriesBytes, scalesBytes, weightsBytes, strBytes};
        for (int a = 0; a < 4; ++a) {
            for (int b = a + 1; b < 4; ++b) {
                if (!rangesDisjoint(offs[a], lens[a], offs[b], lens[b])) return false;
            }
        }
        // Validate scales finiteness.
        for (uint32_t i = 0; i < hdr_.vocabSize; ++i) {
            const float sc = readScale(i);
            if (!std::isfinite(sc) || sc < 0.0f) return false;
        }
        // Validate vocab records bounds & sortedness.
        std::string_view prev;
        for (uint32_t i = 0; i < hdr_.numEntries; ++i) {
            const M2vVocabRec rec = readVocabRec(i);
            if (rec.tokenId >= hdr_.vocabSize) return false;
            if (!rangeValid(rec.strOff, rec.strLen, strBytes)) return false;
            const std::string_view cur = tokenText(rec);
            if (i > 0 && cur < prev) return false;
            prev = cur;
        }
        valid_ = true;
        return true;
    }

    ReadOnlyMappedBlob blob_;
    M2vHeader hdr_{};
    bool valid_ = false;
    std::string path_;
};

// Sibling per-chunk quantized embedding sidecar (<indexPath>.agsem, AGSEM01).
class ChunkSemanticSidecar {
public:
    ChunkSemanticSidecar() = default;
    ChunkSemanticSidecar(const ChunkSemanticSidecar&) = delete;
    ChunkSemanticSidecar& operator=(const ChunkSemanticSidecar&) = delete;

    static inline uint32_t computeRecordStride(uint32_t dim) {
        return static_cast<uint32_t>((8U + dim + 7U) & ~7U);
    }

    bool openMatching(
        const fs::path& sidecarPath,
        uint64_t expectedSrcSize,
        int64_t expectedSrcMtimeNs,
        uint64_t expectedSrcFingerprint,
        uint32_t expectedNumChunks,
        const StaticEmbeddingModel& model
    ) {
        close();
        if (!model.valid()) return false;
        if (!blob_.mapFile(sidecarPath, kMaxSidecarBytes)) return false;
        if (!validateHeader(expectedSrcSize, expectedSrcMtimeNs, expectedSrcFingerprint,
                            expectedNumChunks, model)) {
            close();
            return false;
        }
        return true;
    }

    bool openFromUnownedBuffer(
        const uint8_t* data,
        size_t size,
        uint32_t expectedDim,
        const uint8_t expectedSha[32]
    ) {
        close();
        if (!data || size < sizeof(AgsemHeader) || size > kMaxSidecarBytes) return false;
        blob_.bindUnowned(data, size);
        std::memcpy(&hdr_, data, sizeof(AgsemHeader));
        if (std::memcmp(hdr_.magic, kSidecarMagic, 8) != 0 ||
            hdr_.version != kSidecarVersion ||
            hdr_.dim != expectedDim ||
            hdr_.fileTotalBytes != static_cast<uint64_t>(size) ||
            std::memcmp(hdr_.modelSha256, expectedSha, 32) != 0 ||
            hdr_.recordStride != computeRecordStride(expectedDim) ||
            hdr_.recordsOffset < sizeof(AgsemHeader) ||
            (hdr_.recordsOffset % 8U) != 0) {
            close();
            return false;
        }
        const uint64_t recBytes = static_cast<uint64_t>(hdr_.numChunks) * hdr_.recordStride;
        if (!rangeValid(hdr_.recordsOffset, recBytes, size)) {
            close();
            return false;
        }
        valid_ = true;
        return true;
    }

    void close() {
        blob_.close();
        valid_ = false;
        hdr_ = AgsemHeader{};
    }

    bool valid() const { return valid_; }
    uint32_t numChunks() const { return hdr_.numChunks; }
    uint32_t dim() const { return hdr_.dim; }

    inline float scoreChunk(uint32_t chunkIdx, const QuantizedVec& queryVec) const {
        if (!valid_ || chunkIdx >= hdr_.numChunks || !queryVec.valid) return 0.0f;
        const uint8_t* rec = blob_.data() + hdr_.recordsOffset +
                             static_cast<size_t>(chunkIdx) * hdr_.recordStride;
        if (rec[4] == 0) return 0.0f;
        float sc = 0.0f;
        std::memcpy(&sc, rec, sizeof(float));
        if (!std::isfinite(sc) || sc <= 0.0f) return 0.0f;
        const int8_t* qPtr = reinterpret_cast<const int8_t*>(rec + 8);
        return StaticEmbeddingModel::cosineWithRawRecord(queryVec, qPtr, sc, hdr_.dim);
    }

    static bool writeAtomic(
        const fs::path& sidecarPath,
        uint64_t srcSize,
        int64_t srcMtimeNs,
        uint64_t srcFingerprint,
        const StaticEmbeddingModel& model,
        const std::vector<QuantizedVec>& vectors
    ) {
        if (!model.valid()) return false;
        const uint32_t dim = model.dim();
        const uint32_t stride = computeRecordStride(dim);
        const uint64_t recOff = sizeof(AgsemHeader);
        const uint64_t total = recOff + static_cast<uint64_t>(vectors.size()) * stride;
        if (total > kMaxSidecarBytes) return false;

        AgsemHeader hdr{};
        std::memcpy(hdr.magic, kSidecarMagic, 8);
        hdr.version = kSidecarVersion;
        hdr.dim = dim;
        hdr.fileTotalBytes = total;
        hdr.srcSize = srcSize;
        hdr.srcMtimeNs = srcMtimeNs;
        hdr.srcFingerprint = srcFingerprint;
        hdr.numChunks = static_cast<uint32_t>(vectors.size());
        hdr.recordStride = stride;
        hdr.recordsOffset = recOff;
        std::memcpy(hdr.modelSha256, model.modelSha256(), 32);

        std::error_code ec;
        if (sidecarPath.has_parent_path()) {
            fs::create_directories(sidecarPath.parent_path(), ec);
        }
        // Reject symlink destinations before staging/replacing sidecar.
        const fs::file_status dstSt = fs::symlink_status(sidecarPath, ec);
        if (!ec && fs::is_symlink(dstSt)) return false;

        static std::atomic<uint64_t> tmpSeq{0};
        const uint64_t seq = tmpSeq.fetch_add(1, std::memory_order_relaxed);
#ifdef _WIN32
        const uint64_t pidVal = static_cast<uint64_t>(GetCurrentProcessId());
#else
        const uint64_t pidVal = static_cast<uint64_t>(::getpid());
#endif
        const fs::path tmpPath = sidecarPath.string() + ".tmp." +
                                 std::to_string(pidVal) + "." + std::to_string(seq);
        {
            std::ofstream out(tmpPath, std::ios::binary | std::ios::trunc);
            if (!out) return false;
            out.write(reinterpret_cast<const char*>(&hdr), sizeof(AgsemHeader));
            std::vector<uint8_t> rec(stride, 0);
            for (const auto& v : vectors) {
                std::fill(rec.begin(), rec.end(), 0);
                if (v.valid && v.dim == dim && std::isfinite(v.scale) && v.scale > 0.0f) {
                    std::memcpy(rec.data(), &v.scale, sizeof(float));
                    rec[4] = 1;
                    std::memcpy(rec.data() + 8, v.q.data(), dim);
                }
                out.write(reinterpret_cast<const char*>(rec.data()), stride);
            }
            out.flush();
            if (!out.good()) {
                out.close();
                fs::remove(tmpPath, ec);
                return false;
            }
        }
#ifdef _WIN32
        if (!MoveFileExW(tmpPath.wstring().c_str(), sidecarPath.wstring().c_str(),
                         MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
            fs::remove(tmpPath, ec);
            return false;
        }
#else
        if (::rename(tmpPath.c_str(), sidecarPath.c_str()) != 0) {
            fs::remove(tmpPath, ec);
            return false;
        }
#endif
        return true;
    }

private:
    bool validateHeader(
        uint64_t expectedSrcSize,
        int64_t expectedSrcMtimeNs,
        uint64_t expectedSrcFingerprint,
        uint32_t expectedNumChunks,
        const StaticEmbeddingModel& model
    ) {
        const size_t total = blob_.size();
        if (total < sizeof(AgsemHeader)) return false;
        std::memcpy(&hdr_, blob_.data(), sizeof(AgsemHeader));
        if (std::memcmp(hdr_.magic, kSidecarMagic, 8) != 0) return false;
        if (hdr_.version != kSidecarVersion) return false;
        if (hdr_.dim != model.dim()) return false;
        if (hdr_.fileTotalBytes != static_cast<uint64_t>(total)) return false;
        if (hdr_.srcSize != expectedSrcSize ||
            hdr_.srcMtimeNs != expectedSrcMtimeNs ||
            hdr_.srcFingerprint != expectedSrcFingerprint ||
            hdr_.numChunks != expectedNumChunks) {
            return false;
        }
        if (std::memcmp(hdr_.modelSha256, model.modelSha256(), 32) != 0) return false;
        if (hdr_.recordStride != computeRecordStride(model.dim())) return false;
        if (hdr_.recordsOffset < sizeof(AgsemHeader) || (hdr_.recordsOffset % 8U) != 0) {
            return false;
        }
        const uint64_t recBytes = static_cast<uint64_t>(hdr_.numChunks) * hdr_.recordStride;
        if (!rangeValid(hdr_.recordsOffset, recBytes, total)) return false;
        valid_ = true;
        return true;
    }

    ReadOnlyMappedBlob blob_;
    AgsemHeader hdr_{};
    bool valid_ = false;
};

// Process-wide cached static embedding model loader (thread-safe, zero-overhead when absent).
inline std::shared_ptr<StaticEmbeddingModel> loadGlobalSemanticModel() {
    if (semanticModeDisabledByEnv()) return nullptr;
    const std::string resolved = resolveDefaultModelPath();
    if (resolved.empty()) return nullptr;

    static std::mutex mu;
    static std::string cachedPath;
    static std::shared_ptr<StaticEmbeddingModel> cachedModel;
    static bool attempted = false;

    std::lock_guard<std::mutex> lock(mu);
    if (attempted && cachedPath == resolved) {
        return cachedModel;
    }
    cachedPath = resolved;
    attempted = true;
    cachedModel.reset();

    std::error_code ec;
    const fs::path p(resolved);
    if (!fs::is_regular_file(p, ec)) return nullptr;
    auto model = std::make_shared<StaticEmbeddingModel>();
    if (model->openFile(p)) {
        cachedModel = std::move(model);
    }
    return cachedModel;
}

} // namespace anisguard_sem
