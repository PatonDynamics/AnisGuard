#pragma once
// AnisGuard C++17 Core Module: Cross-Platform Zero-Copy Binary Memory-Mapped Index
//
// Format: "AGMMAP01" sidecar (<indexPath>.agbin) written atomically alongside index.bin.
// Provides O(log V) binary-searched terms, zero-copy (docId, tf) posting lists,
// zero-copy chunk content slices, precomputed stop-word penalties, and direct
// 1024-bit FlyHash arrays via POSIX mmap() / Windows MapViewOfFile().
//
// Invariants:
// - Never replaces or alters legacy index.bin text format (100% test compatibility).
// - Strictly validates source index.bin fingerprint (size, mtime_ns, FNV-1a-64 hash)
//   and every internal table offset/length before exposing any pointer.
// - Corrupt, truncated, symlinked, or stale sidecars cleanly return false and fall
//   back to loadIndex() without crashing.

#include <algorithm>
#include <array>
#include <atomic>
#include <cerrno>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <limits>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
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

#include "flyhash_experiment.hpp"

namespace anisguard_mmap {

namespace fs = std::filesystem;

constexpr char kMmapMagic[8] = {'A', 'G', 'M', 'M', 'A', 'P', '0', '1'};
constexpr uint32_t kMmapVersion = 1U;
constexpr uint64_t kMaxMmapFileBytes = 2ULL * 1024ULL * 1024ULL * 1024ULL;
constexpr uint32_t kMaxSectionRecords = 20000000U;
constexpr uint64_t kFullFingerprintThresholdBytes = 262144ULL;

struct MmapHeader {
    char magic[8];
    uint32_t version;
    uint32_t flags;
    uint64_t fileTotalBytes;
    uint64_t srcSize;
    int64_t srcMtimeNs;
    uint64_t srcFingerprint;
    double avgDocLen;

    uint32_t numChunks;
    uint32_t numUniqueFiles;
    uint32_t numTerms;
    uint32_t numPostings;
    uint32_t numSources;
    uint32_t numHebbian;
    uint32_t sourceManifestComplete;
    uint32_t hasFlyCodes;

    uint64_t uniqueFilesOffset;
    uint64_t chunksOffset;
    uint64_t termsOffset;
    uint64_t postingsOffset;
    uint64_t sourcesOffset;
    uint64_t hebbianOffset;
    uint64_t flyCodesOffset;
    uint64_t stringPoolOffset;
    uint64_t stringPoolBytes;
};

struct MmapFileRec {
    uint32_t pathOff;
    uint32_t pathLen;
    uint32_t docStart;
    uint32_t docCount;
};

struct MmapChunkRec {
    uint32_t fileId;
    uint32_t tokenCount;
    uint32_t contentOff;
    uint32_t contentLen;
    uint32_t lineCount;
    int32_t lineStart;
    float stopWordPenalty;
    uint32_t reserved;
};

struct MmapTermRec {
    uint32_t termOff;
    uint32_t termLen;
    uint32_t postingStart;
    uint32_t postingCount;
    double idf;
};

struct MmapPostingRec {
    uint32_t docId;
    uint32_t tf;
};

struct MmapSourceRec {
    uint32_t pathOff;
    uint32_t pathLen;
    uint32_t metaOff;
    uint32_t metaLen;
    uint32_t shaOff;
    uint32_t shaLen;
};

struct MmapHebbianRec {
    uint32_t aOff;
    uint32_t aLen;
    uint32_t bOff;
    uint32_t bLen;
    double weight;
};

struct MmapFlyRec {
    uint64_t bits[anisguard_flyhash::kFlyWords];
    uint8_t empty;
    uint8_t pad[7];
};

static_assert(sizeof(MmapHeader) == 160, "Unexpected MmapHeader size");
static_assert(sizeof(MmapFileRec) == 16, "Unexpected MmapFileRec size");
static_assert(sizeof(MmapChunkRec) == 32, "Unexpected MmapChunkRec size");
static_assert(sizeof(MmapTermRec) == 24, "Unexpected MmapTermRec size");
static_assert(sizeof(MmapPostingRec) == 8, "Unexpected MmapPostingRec size");
static_assert(sizeof(MmapSourceRec) == 24, "Unexpected MmapSourceRec size");
static_assert(sizeof(MmapHebbianRec) == 24, "Unexpected MmapHebbianRec size");
static_assert(sizeof(MmapFlyRec) == 136, "Unexpected MmapFlyRec size");

struct SourceFileFingerprint {
    uint64_t size = 0;
    int64_t mtimeNs = 0;
    uint64_t hash = 0;
    bool valid = false;
};

inline uint64_t fnv1a64Update(uint64_t h, const uint8_t* data, size_t len) {
    for (size_t i = 0; i < len; ++i) {
        h ^= static_cast<uint64_t>(data[i]);
        h *= 1099511628211ULL;
    }
    return h;
}

inline bool isSymlinkOrReparsePoint(const fs::path& path) {
#ifdef _WIN32
    const DWORD attrs = ::GetFileAttributesW(path.wstring().c_str());
    return attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_REPARSE_POINT) != 0;
#else
    struct stat info{};
    return ::lstat(path.c_str(), &info) == 0 && S_ISLNK(info.st_mode);
#endif
}

inline fs::path sidecarPathForIndex(const fs::path& indexPath) {
    fs::path out = indexPath;
    out += ".agbin";
    return out;
}

inline SourceFileFingerprint computeIndexFileFingerprint(const fs::path& indexPath) {
    SourceFileFingerprint fp;
    if (isSymlinkOrReparsePoint(indexPath)) return fp;
    std::error_code ec;
    const fs::file_status st = fs::symlink_status(indexPath, ec);
    if (ec || fs::is_symlink(st) || !fs::is_regular_file(st)) return fp;

    const uint64_t sz = static_cast<uint64_t>(fs::file_size(indexPath, ec));
    if (ec) return fp;

    int64_t mtimeNs = 0;
#ifndef _WIN32
    struct stat info{};
    if (::lstat(indexPath.c_str(), &info) != 0 || !S_ISREG(info.st_mode)) return fp;
    const int64_t maxSec = std::numeric_limits<int64_t>::max() / 1000000000LL - 1LL;
    const int64_t minSec = std::numeric_limits<int64_t>::min() / 1000000000LL + 1LL;
    const int64_t clampedSec = std::max(minSec, std::min(maxSec, static_cast<int64_t>(info.st_mtim.tv_sec)));
    mtimeNs = clampedSec * 1000000000LL + static_cast<int64_t>(info.st_mtim.tv_nsec);
#else
    const auto wt = fs::last_write_time(indexPath, ec);
    if (ec) return fp;
    mtimeNs = static_cast<int64_t>(wt.time_since_epoch().count());
#endif

    std::ifstream in(indexPath, std::ios::binary);
    if (!in.is_open()) return fp;

    uint64_t h = 14695981039346656037ULL;
    h = fnv1a64Update(h, reinterpret_cast<const uint8_t*>(&sz), sizeof(sz));

    std::array<uint8_t, 4096> buf{};
    if (sz <= kFullFingerprintThresholdBytes) {
        while (in) {
            in.read(reinterpret_cast<char*>(buf.data()), static_cast<std::streamsize>(buf.size()));
            const std::streamsize got = in.gcount();
            if (got > 0) h = fnv1a64Update(h, buf.data(), static_cast<size_t>(got));
        }
        if (in.bad()) return fp;
    } else {
        const std::array<uint64_t, 3> offsets = {0ULL, (sz / 2ULL) - 2048ULL, sz - 4096ULL};
        for (uint64_t off : offsets) {
            in.clear();
            in.seekg(static_cast<std::streamoff>(off), std::ios::beg);
            if (!in) return fp;
            in.read(reinterpret_cast<char*>(buf.data()), static_cast<std::streamsize>(buf.size()));
            const std::streamsize got = in.gcount();
            if (got <= 0) return fp;
            h = fnv1a64Update(h, buf.data(), static_cast<size_t>(got));
        }
    }

    fp.size = sz;
    fp.mtimeNs = mtimeNs;
    fp.hash = h;
    fp.valid = true;
    return fp;
}

class MmapIndexView {
public:
    MmapIndexView() = default;
    ~MmapIndexView() { closeMapping(); }

    MmapIndexView(const MmapIndexView&) = delete;
    MmapIndexView& operator=(const MmapIndexView&) = delete;

    // Pure in-memory validation & view binding (directly fuzzable by libFuzzer).
    bool bindUnownedBuffer(const uint8_t* data, size_t len) {
        closeMapping();
        if (!data || len < sizeof(MmapHeader) || len > kMaxMmapFileBytes) return false;
        return parseAndValidate(data, len);
    }

    bool openFile(const fs::path& agbinPath, const SourceFileFingerprint* expectedFp = nullptr) {
        closeMapping();
        if (isSymlinkOrReparsePoint(agbinPath)) return false;
        std::error_code ec;
        const fs::file_status st = fs::symlink_status(agbinPath, ec);
        if (ec || fs::is_symlink(st) || !fs::is_regular_file(st)) return false;

#ifdef _WIN32
        const std::wstring wpath = agbinPath.wstring();
        HANDLE hFile = ::CreateFileW(
            wpath.c_str(),
            GENERIC_READ,
            FILE_SHARE_READ | FILE_SHARE_DELETE,
            nullptr,
            OPEN_EXISTING,
            FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT,
            nullptr
        );
        if (hFile == INVALID_HANDLE_VALUE) return false;
        BY_HANDLE_FILE_INFORMATION fi{};
        if (!::GetFileInformationByHandle(hFile, &fi) ||
            (fi.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) != 0 ||
            (fi.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0) {
            ::CloseHandle(hFile);
            return false;
        }
        LARGE_INTEGER fileSizeLi{};
        if (!::GetFileSizeEx(hFile, &fileSizeLi) ||
            fileSizeLi.QuadPart < static_cast<LONGLONG>(sizeof(MmapHeader)) ||
            static_cast<uint64_t>(fileSizeLi.QuadPart) > kMaxMmapFileBytes) {
            ::CloseHandle(hFile);
            return false;
        }
        HANDLE hMap = ::CreateFileMappingW(hFile, nullptr, PAGE_READONLY, 0, 0, nullptr);
        if (!hMap) {
            ::CloseHandle(hFile);
            return false;
        }
        void* mapped = ::MapViewOfFile(hMap, FILE_MAP_READ, 0, 0, 0);
        if (!mapped) {
            ::CloseHandle(hMap);
            ::CloseHandle(hFile);
            return false;
        }
        winFile_ = hFile;
        winMap_ = hMap;
        ownedMap_ = mapped;
        ownedSize_ = static_cast<size_t>(fileSizeLi.QuadPart);
#else
        const int fd = ::open(agbinPath.c_str(), O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
        if (fd < 0) return false;
        struct stat info{};
        if (::fstat(fd, &info) != 0 || !S_ISREG(info.st_mode) ||
            info.st_size < static_cast<off_t>(sizeof(MmapHeader)) ||
            static_cast<uint64_t>(info.st_size) > kMaxMmapFileBytes) {
            ::close(fd);
            return false;
        }
        const size_t mapSize = static_cast<size_t>(info.st_size);
        void* mapped = ::mmap(nullptr, mapSize, PROT_READ, MAP_PRIVATE, fd, 0);
        ::close(fd);
        if (mapped == MAP_FAILED) return false;
        ownedMap_ = mapped;
        ownedSize_ = mapSize;
#endif

        if (!parseAndValidate(static_cast<const uint8_t*>(ownedMap_), ownedSize_)) {
            closeMapping();
            return false;
        }
        if (expectedFp && expectedFp->valid) {
            if (header_.srcSize != expectedFp->size ||
                header_.srcMtimeNs != expectedFp->mtimeNs ||
                header_.srcFingerprint != expectedFp->hash) {
                closeMapping();
                return false;
            }
        }
        return true;
    }

    bool valid() const { return valid_; }
    const MmapHeader& header() const { return header_; }
    uint32_t numChunks() const { return valid_ ? header_.numChunks : 0U; }
    uint32_t numUniqueFiles() const { return valid_ ? header_.numUniqueFiles : 0U; }
    uint32_t numTerms() const { return valid_ ? header_.numTerms : 0U; }
    uint32_t numPostings() const { return valid_ ? header_.numPostings : 0U; }
    uint32_t numSources() const { return valid_ ? header_.numSources : 0U; }
    uint32_t numHebbian() const { return valid_ ? header_.numHebbian : 0U; }
    bool hasFlyCodes() const { return valid_ && rawBase_ != nullptr && header_.hasFlyCodes != 0 && header_.numChunks > 0; }

    std::string_view stringSlice(uint32_t off, uint32_t len) const {
        if (!valid_ || !stringPool_ || static_cast<uint64_t>(off) + static_cast<uint64_t>(len) > header_.stringPoolBytes) {
            return std::string_view();
        }
        return std::string_view(stringPool_ + off, len);
    }

    MmapFileRec fileRec(uint32_t i) const {
        if (!valid_ || !rawBase_ || i >= header_.numUniqueFiles) return MmapFileRec{};
        return readRecAt<MmapFileRec>(rawBase_, header_.uniqueFilesOffset, i);
    }
    MmapChunkRec chunkRec(uint32_t i) const {
        if (!valid_ || !rawBase_ || i >= header_.numChunks) return MmapChunkRec{};
        return readRecAt<MmapChunkRec>(rawBase_, header_.chunksOffset, i);
    }
    MmapTermRec termRec(uint32_t i) const {
        if (!valid_ || !rawBase_ || i >= header_.numTerms) return MmapTermRec{};
        return readRecAt<MmapTermRec>(rawBase_, header_.termsOffset, i);
    }
    MmapPostingRec postingRec(uint32_t i) const {
        if (!valid_ || !rawBase_ || i >= header_.numPostings) return MmapPostingRec{};
        return readRecAt<MmapPostingRec>(rawBase_, header_.postingsOffset, i);
    }
    MmapSourceRec sourceRec(uint32_t i) const {
        if (!valid_ || !rawBase_ || i >= header_.numSources) return MmapSourceRec{};
        return readRecAt<MmapSourceRec>(rawBase_, header_.sourcesOffset, i);
    }
    MmapHebbianRec hebbianRec(uint32_t i) const {
        if (!valid_ || !rawBase_ || i >= header_.numHebbian) return MmapHebbianRec{};
        return readRecAt<MmapHebbianRec>(rawBase_, header_.hebbianOffset, i);
    }

    std::string_view termText(uint32_t i) const {
        const MmapTermRec r = termRec(i);
        return stringSlice(r.termOff, r.termLen);
    }

    std::string_view filePathText(uint32_t fileId) const {
        const MmapFileRec r = fileRec(fileId);
        return stringSlice(r.pathOff, r.pathLen);
    }

    std::string_view chunkContent(uint32_t docId) const {
        const MmapChunkRec r = chunkRec(docId);
        return stringSlice(r.contentOff, r.contentLen);
    }

    // O(log V) binary search over lexicographically sorted mapped terms.
    std::optional<MmapTermRec> findTerm(std::string_view needle) const {
        if (!valid_ || !rawBase_ || header_.numTerms == 0) return std::nullopt;
        uint32_t lo = 0;
        uint32_t hi = header_.numTerms;
        while (lo < hi) {
            const uint32_t mid = lo + ((hi - lo) >> 1);
            const MmapTermRec rec = readRecAt<MmapTermRec>(rawBase_, header_.termsOffset, mid);
            const std::string_view midText = stringSlice(rec.termOff, rec.termLen);
            const int cmp = midText.compare(needle);
            if (cmp < 0) {
                lo = mid + 1;
            } else if (cmp > 0) {
                hi = mid;
            } else {
                return rec;
            }
        }
        return std::nullopt;
    }

    // O(log V) lower_bound index for first term starting with firstChar.
    uint32_t lowerBoundChar(char firstChar) const {
        if (!valid_ || !rawBase_ || header_.numTerms == 0) return 0;
        const std::string_view key(&firstChar, 1);
        uint32_t lo = 0;
        uint32_t hi = header_.numTerms;
        while (lo < hi) {
            const uint32_t mid = lo + ((hi - lo) >> 1);
            if (termText(mid).compare(key) < 0) {
                lo = mid + 1;
            } else {
                hi = mid;
            }
        }
        return lo;
    }

    double flySimilarityToDoc(const anisguard_flyhash::FlyCode& queryFly, uint32_t docId) const {
        if (!hasFlyCodes() || queryFly.empty || docId >= header_.numChunks) return 0.0;
        const MmapFlyRec rec = readRecAt<MmapFlyRec>(rawBase_, header_.flyCodesOffset, docId);
        if (rec.empty != 0) return 0.0;
        uint32_t overlap = 0;
        for (size_t w = 0; w < anisguard_flyhash::kFlyWords; ++w) {
            overlap += anisguard_flyhash::portablePopcount64(queryFly.bits[w] & rec.bits[w]);
        }
        return static_cast<double>(overlap) / static_cast<double>(anisguard_flyhash::kFlyActiveBits);
    }

    anisguard_flyhash::FlyCode copyFlyCode(uint32_t docId) const {
        anisguard_flyhash::FlyCode code;
        if (!hasFlyCodes() || docId >= header_.numChunks) return code;
        const MmapFlyRec rec = readRecAt<MmapFlyRec>(rawBase_, header_.flyCodesOffset, docId);
        if (rec.empty != 0) return code;
        for (size_t w = 0; w < anisguard_flyhash::kFlyWords; ++w) {
            code.bits[w] = rec.bits[w];
        }
        code.empty = false;
        return code;
    }

private:
    template <typename T>
    static inline T readRecAt(const uint8_t* base, uint64_t tableOffset, uint32_t idx) {
        T rec{};
        std::memcpy(&rec, base + tableOffset + static_cast<uint64_t>(idx) * sizeof(T), sizeof(T));
        return rec;
    }

    static bool checkRange(uint64_t offset, uint32_t count, size_t elemSize, size_t align, size_t totalLen) {
        if (count > kMaxSectionRecords) return false;
        if (offset > totalLen) return false;
        if (count == 0) return true;
        if ((offset % align) != 0) return false;
        const uint64_t bytes = static_cast<uint64_t>(count) * static_cast<uint64_t>(elemSize);
        return bytes <= static_cast<uint64_t>(totalLen) - offset;
    }

    static bool validSlice(uint32_t off, uint32_t len, uint64_t poolBytes) {
        return static_cast<uint64_t>(off) <= poolBytes &&
               static_cast<uint64_t>(len) <= poolBytes - static_cast<uint64_t>(off);
    }

    bool parseAndValidate(const uint8_t* data, size_t len) {
        MmapHeader hdr{};
        std::memcpy(&hdr, data, sizeof(MmapHeader));
        if (std::memcmp(hdr.magic, kMmapMagic, sizeof(kMmapMagic)) != 0) return false;
        if (hdr.version != kMmapVersion) return false;
        if (hdr.fileTotalBytes != static_cast<uint64_t>(len)) return false;
        if (!std::isfinite(hdr.avgDocLen) || !(hdr.avgDocLen >= 0.0) || hdr.avgDocLen > 1e9) return false;

        if (!checkRange(hdr.uniqueFilesOffset, hdr.numUniqueFiles, sizeof(MmapFileRec), alignof(MmapFileRec), len)) return false;
        if (!checkRange(hdr.chunksOffset, hdr.numChunks, sizeof(MmapChunkRec), alignof(MmapChunkRec), len)) return false;
        if (!checkRange(hdr.termsOffset, hdr.numTerms, sizeof(MmapTermRec), alignof(MmapTermRec), len)) return false;
        if (!checkRange(hdr.postingsOffset, hdr.numPostings, sizeof(MmapPostingRec), alignof(MmapPostingRec), len)) return false;
        if (!checkRange(hdr.sourcesOffset, hdr.numSources, sizeof(MmapSourceRec), alignof(MmapSourceRec), len)) return false;
        if (!checkRange(hdr.hebbianOffset, hdr.numHebbian, sizeof(MmapHebbianRec), alignof(MmapHebbianRec), len)) return false;
        if (hdr.hasFlyCodes != 0) {
            if (!checkRange(hdr.flyCodesOffset, hdr.numChunks, sizeof(MmapFlyRec), alignof(MmapFlyRec), len)) return false;
        }
        if (hdr.stringPoolOffset > len || hdr.stringPoolBytes > static_cast<uint64_t>(len) - hdr.stringPoolOffset) {
            return false;
        }

        // Enforce strictly disjoint, non-overlapping sections (header + all non-empty tables + string pool).
        std::vector<std::pair<uint64_t, uint64_t>> spans;
        spans.reserve(9);
        spans.push_back({0ULL, static_cast<uint64_t>(sizeof(MmapHeader))});
        auto addSpan = [&](uint64_t off, uint64_t bytes) {
            if (bytes > 0) spans.push_back({off, off + bytes});
        };
        addSpan(hdr.uniqueFilesOffset, static_cast<uint64_t>(hdr.numUniqueFiles) * sizeof(MmapFileRec));
        addSpan(hdr.chunksOffset, static_cast<uint64_t>(hdr.numChunks) * sizeof(MmapChunkRec));
        addSpan(hdr.termsOffset, static_cast<uint64_t>(hdr.numTerms) * sizeof(MmapTermRec));
        addSpan(hdr.postingsOffset, static_cast<uint64_t>(hdr.numPostings) * sizeof(MmapPostingRec));
        addSpan(hdr.sourcesOffset, static_cast<uint64_t>(hdr.numSources) * sizeof(MmapSourceRec));
        addSpan(hdr.hebbianOffset, static_cast<uint64_t>(hdr.numHebbian) * sizeof(MmapHebbianRec));
        if (hdr.hasFlyCodes != 0) {
            addSpan(hdr.flyCodesOffset, static_cast<uint64_t>(hdr.numChunks) * sizeof(MmapFlyRec));
        }
        addSpan(hdr.stringPoolOffset, hdr.stringPoolBytes);
        std::sort(spans.begin(), spans.end());
        for (size_t i = 1; i < spans.size(); ++i) {
            if (spans[i - 1].second > spans[i].first) return false;
        }

        const char* pool = reinterpret_cast<const char*>(data + hdr.stringPoolOffset);

        for (uint32_t i = 0; i < hdr.numUniqueFiles; ++i) {
            const MmapFileRec uf = readRecAt<MmapFileRec>(data, hdr.uniqueFilesOffset, i);
            if (!validSlice(uf.pathOff, uf.pathLen, hdr.stringPoolBytes)) return false;
            if (static_cast<uint64_t>(uf.docStart) + static_cast<uint64_t>(uf.docCount) >
                static_cast<uint64_t>(hdr.numChunks)) {
                return false;
            }
        }
        for (uint32_t i = 0; i < hdr.numChunks; ++i) {
            const MmapChunkRec ch = readRecAt<MmapChunkRec>(data, hdr.chunksOffset, i);
            if (ch.fileId >= hdr.numUniqueFiles) return false;
            if (!validSlice(ch.contentOff, ch.contentLen, hdr.stringPoolBytes)) return false;
            const bool validPenalty = std::isfinite(ch.stopWordPenalty) &&
                (ch.stopWordPenalty == -1.0f ||
                 (ch.stopWordPenalty >= 0.0f && ch.stopWordPenalty <= 2.0f));
            if (!validPenalty) return false;
        }
        std::string_view prevTerm;
        for (uint32_t i = 0; i < hdr.numTerms; ++i) {
            const MmapTermRec tr = readRecAt<MmapTermRec>(data, hdr.termsOffset, i);
            if (!validSlice(tr.termOff, tr.termLen, hdr.stringPoolBytes)) return false;
            if (static_cast<uint64_t>(tr.postingStart) + static_cast<uint64_t>(tr.postingCount) >
                static_cast<uint64_t>(hdr.numPostings)) {
                return false;
            }
            if (!std::isfinite(tr.idf) || !(tr.idf >= 0.0 && tr.idf < 1e6)) return false;
            const std::string_view cur(pool + tr.termOff, tr.termLen);
            if (i > 0 && cur.compare(prevTerm) <= 0) return false;
            prevTerm = cur;
        }
        for (uint32_t i = 0; i < hdr.numPostings; ++i) {
            const MmapPostingRec po = readRecAt<MmapPostingRec>(data, hdr.postingsOffset, i);
            if (po.docId >= hdr.numChunks) return false;
        }
        for (uint32_t i = 0; i < hdr.numSources; ++i) {
            const MmapSourceRec sr = readRecAt<MmapSourceRec>(data, hdr.sourcesOffset, i);
            if (!validSlice(sr.pathOff, sr.pathLen, hdr.stringPoolBytes)) return false;
            if (!validSlice(sr.metaOff, sr.metaLen, hdr.stringPoolBytes)) return false;
            if (!validSlice(sr.shaOff, sr.shaLen, hdr.stringPoolBytes)) return false;
        }
        for (uint32_t i = 0; i < hdr.numHebbian; ++i) {
            const MmapHebbianRec hb = readRecAt<MmapHebbianRec>(data, hdr.hebbianOffset, i);
            if (!validSlice(hb.aOff, hb.aLen, hdr.stringPoolBytes)) return false;
            if (!validSlice(hb.bOff, hb.bLen, hdr.stringPoolBytes)) return false;
            if (!std::isfinite(hb.weight) || !(hb.weight >= -1e6 && hb.weight <= 1e6)) return false;
        }

        header_ = hdr;
        rawBase_ = data;
        rawSize_ = len;
        stringPool_ = pool;
        valid_ = true;
        return true;
    }

    void closeMapping() {
        valid_ = false;
        header_ = MmapHeader{};
        rawBase_ = nullptr;
        rawSize_ = 0;
        stringPool_ = nullptr;
#ifdef _WIN32
        if (ownedMap_) {
            ::UnmapViewOfFile(ownedMap_);
            ownedMap_ = nullptr;
        }
        if (winMap_) {
            ::CloseHandle(winMap_);
            winMap_ = nullptr;
        }
        if (winFile_ != INVALID_HANDLE_VALUE) {
            ::CloseHandle(winFile_);
            winFile_ = INVALID_HANDLE_VALUE;
        }
#else
        if (ownedMap_) {
            ::munmap(ownedMap_, ownedSize_);
            ownedMap_ = nullptr;
        }
#endif
        ownedSize_ = 0;
    }

    bool valid_ = false;
    MmapHeader header_{};
    const uint8_t* rawBase_ = nullptr;
    size_t rawSize_ = 0;
    const char* stringPool_ = nullptr;

    void* ownedMap_ = nullptr;
    size_t ownedSize_ = 0;
#ifdef _WIN32
    HANDLE winFile_ = INVALID_HANDLE_VALUE;
    HANDLE winMap_ = nullptr;
#endif
};

// Builder utility: writes a validated AGMMAP01 binary file atomically via temp file + replace.
struct MmapBuildInput {
    SourceFileFingerprint srcFp;
    double avgDocLen = 0.0;
    bool sourceManifestComplete = false;
    std::vector<MmapFileRec> uniqueFiles;
    std::vector<MmapChunkRec> chunks;
    std::vector<MmapTermRec> terms;       // Must be lexicographically sorted by term text
    std::vector<MmapPostingRec> postings;
    std::vector<MmapSourceRec> sources;
    std::vector<MmapHebbianRec> hebbian;
    std::vector<MmapFlyRec> flyCodes;     // Either empty or size == chunks.size()
    std::string stringPool;
};

inline bool alignUp8Checked(uint64_t v, uint64_t& out) {
    if (v > std::numeric_limits<uint64_t>::max() - 7ULL) return false;
    out = (v + 7ULL) & ~7ULL;
    return true;
}

inline bool writeMmapIndexAtomic(const MmapBuildInput& input, const fs::path& agbinPath) {
    if (!input.srcFp.valid) return false;
    if (!input.flyCodes.empty() && input.flyCodes.size() != input.chunks.size()) return false;
    if (input.chunks.size() > kMaxSectionRecords ||
        input.uniqueFiles.size() > kMaxSectionRecords ||
        input.terms.size() > kMaxSectionRecords ||
        input.postings.size() > kMaxSectionRecords ||
        input.sources.size() > kMaxSectionRecords ||
        input.hebbian.size() > kMaxSectionRecords ||
        input.stringPool.size() > kMaxMmapFileBytes) {
        return false;
    }

    MmapHeader hdr{};
    std::memcpy(hdr.magic, kMmapMagic, sizeof(kMmapMagic));
    hdr.version = kMmapVersion;
    hdr.flags = 0U;
    hdr.srcSize = input.srcFp.size;
    hdr.srcMtimeNs = input.srcFp.mtimeNs;
    hdr.srcFingerprint = input.srcFp.hash;
    hdr.avgDocLen = std::isfinite(input.avgDocLen) ? input.avgDocLen : 0.0;
    hdr.numChunks = static_cast<uint32_t>(input.chunks.size());
    hdr.numUniqueFiles = static_cast<uint32_t>(input.uniqueFiles.size());
    hdr.numTerms = static_cast<uint32_t>(input.terms.size());
    hdr.numPostings = static_cast<uint32_t>(input.postings.size());
    hdr.numSources = static_cast<uint32_t>(input.sources.size());
    hdr.numHebbian = static_cast<uint32_t>(input.hebbian.size());
    hdr.sourceManifestComplete = input.sourceManifestComplete ? 1U : 0U;
    hdr.hasFlyCodes = (!input.flyCodes.empty()) ? 1U : 0U;

    uint64_t cur = 0;
    if (!alignUp8Checked(sizeof(MmapHeader), cur)) return false;
    auto advance = [&](uint64_t& slot, uint64_t bytes) -> bool {
        slot = cur;
        if (bytes > kMaxMmapFileBytes || cur > kMaxMmapFileBytes - bytes) return false;
        return alignUp8Checked(cur + bytes, cur) && cur <= kMaxMmapFileBytes;
    };
    if (!advance(hdr.uniqueFilesOffset, static_cast<uint64_t>(input.uniqueFiles.size()) * sizeof(MmapFileRec))) return false;
    if (!advance(hdr.chunksOffset, static_cast<uint64_t>(input.chunks.size()) * sizeof(MmapChunkRec))) return false;
    if (!advance(hdr.termsOffset, static_cast<uint64_t>(input.terms.size()) * sizeof(MmapTermRec))) return false;
    if (!advance(hdr.postingsOffset, static_cast<uint64_t>(input.postings.size()) * sizeof(MmapPostingRec))) return false;
    if (!advance(hdr.sourcesOffset, static_cast<uint64_t>(input.sources.size()) * sizeof(MmapSourceRec))) return false;
    if (!advance(hdr.hebbianOffset, static_cast<uint64_t>(input.hebbian.size()) * sizeof(MmapHebbianRec))) return false;
    hdr.flyCodesOffset = cur;
    if (hdr.hasFlyCodes) {
        if (!advance(hdr.flyCodesOffset, static_cast<uint64_t>(input.flyCodes.size()) * sizeof(MmapFlyRec))) return false;
    }
    hdr.stringPoolOffset = cur;
    hdr.stringPoolBytes = static_cast<uint64_t>(input.stringPool.size());
    if (hdr.stringPoolBytes > kMaxMmapFileBytes - cur) return false;
    hdr.fileTotalBytes = cur + hdr.stringPoolBytes;

    if (isSymlinkOrReparsePoint(agbinPath)) return false;
    std::error_code ec;
    const fs::file_status destSt = fs::symlink_status(agbinPath, ec);
    if (!ec && (fs::is_symlink(destSt) || fs::is_directory(destSt))) return false;

    static std::atomic<uint64_t> tmpSeq{0};
    const uint64_t seq = tmpSeq.fetch_add(1ULL, std::memory_order_relaxed);
#ifdef _WIN32
    const unsigned long long pidVal = static_cast<unsigned long long>(::GetCurrentProcessId());
#else
    const unsigned long long pidVal = static_cast<unsigned long long>(::getpid());
#endif
    const std::string uniqueSuffix =
        ".tmp." + std::to_string(pidVal) + "." + std::to_string(seq) + "." +
        std::to_string(static_cast<unsigned long long>(
            std::chrono::steady_clock::now().time_since_epoch().count()
        ));

    // Zero pad bytes in FlyHash records to avoid leaking stack/heap padding.
    std::vector<MmapFlyRec> sanitizedFly;
    if (hdr.hasFlyCodes) {
        sanitizedFly = input.flyCodes;
        for (auto& fr : sanitizedFly) std::memset(fr.pad, 0, sizeof(fr.pad));
    }

#ifdef _WIN32
    fs::path tmpPath = agbinPath;
    tmpPath += uniqueSuffix;
    auto cleanupTmp = [&]() {
        std::error_code ignored;
        fs::remove(tmpPath, ignored);
    };
    HANDLE hOut = ::CreateFileW(
        tmpPath.wstring().c_str(),
        GENERIC_WRITE,
        0,
        nullptr,
        CREATE_NEW,
        FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT,
        nullptr
    );
    if (hOut == INVALID_HANDLE_VALUE) return false;

    uint64_t written = 0;
    auto writeAll = [&](const void* ptr, size_t bytes) -> bool {
        const uint8_t* p = static_cast<const uint8_t*>(ptr);
        size_t rem = bytes;
        while (rem > 0) {
            const DWORD chunk = static_cast<DWORD>(std::min<size_t>(rem, 16ULL * 1024ULL * 1024ULL));
            DWORD did = 0;
            if (!::WriteFile(hOut, p, chunk, &did, nullptr) || did == 0) return false;
            p += did;
            rem -= did;
            written += did;
        }
        return true;
    };
    auto padTo = [&](uint64_t target) -> bool {
        if (written > target) return false;
        static const uint8_t kZeros[8] = {0, 0, 0, 0, 0, 0, 0, 0};
        while (written < target) {
            const size_t chunk = static_cast<size_t>(std::min<uint64_t>(8ULL, target - written));
            if (!writeAll(kZeros, chunk)) return false;
        }
        return true;
    };
    auto writeSection = [&](uint64_t offset, const void* ptr, size_t bytes) -> bool {
        if (!padTo(offset)) return false;
        return bytes == 0 || writeAll(ptr, bytes);
    };

    bool ok = writeAll(&hdr, sizeof(hdr)) &&
        writeSection(hdr.uniqueFilesOffset, input.uniqueFiles.data(), input.uniqueFiles.size() * sizeof(MmapFileRec)) &&
        writeSection(hdr.chunksOffset, input.chunks.data(), input.chunks.size() * sizeof(MmapChunkRec)) &&
        writeSection(hdr.termsOffset, input.terms.data(), input.terms.size() * sizeof(MmapTermRec)) &&
        writeSection(hdr.postingsOffset, input.postings.data(), input.postings.size() * sizeof(MmapPostingRec)) &&
        writeSection(hdr.sourcesOffset, input.sources.data(), input.sources.size() * sizeof(MmapSourceRec)) &&
        writeSection(hdr.hebbianOffset, input.hebbian.data(), input.hebbian.size() * sizeof(MmapHebbianRec)) &&
        (!hdr.hasFlyCodes || writeSection(hdr.flyCodesOffset, sanitizedFly.data(), sanitizedFly.size() * sizeof(MmapFlyRec))) &&
        writeSection(hdr.stringPoolOffset, input.stringPool.data(), input.stringPool.size()) &&
        (::FlushFileBuffers(hOut) != 0);
    ::CloseHandle(hOut);
    if (!ok || isSymlinkOrReparsePoint(agbinPath)) {
        cleanupTmp();
        return false;
    }
    bool moved = false;
    for (int attempt = 0; attempt < 5; ++attempt) {
        if (::MoveFileExW(tmpPath.wstring().c_str(), agbinPath.wstring().c_str(),
                          MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
            moved = true;
            break;
        }
        const DWORD err = ::GetLastError();
        if (err != ERROR_ACCESS_DENIED && err != ERROR_SHARING_VIOLATION) break;
        ::Sleep(15);
    }
    if (!moved) {
        cleanupTmp();
        return false;
    }
    return true;
#else
    const fs::path parentDir = agbinPath.has_parent_path() ? agbinPath.parent_path() : fs::path(".");
    const std::string destLeaf = agbinPath.filename().string();
    if (destLeaf.empty() || destLeaf == "." || destLeaf == "..") return false;
    const std::string tmpLeaf = destLeaf + uniqueSuffix;

    const int dirFd = ::open(parentDir.c_str(), O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (dirFd < 0) return false;

    struct stat destInfo{};
    if (::fstatat(dirFd, destLeaf.c_str(), &destInfo, AT_SYMLINK_NOFOLLOW) == 0) {
        if (!S_ISREG(destInfo.st_mode)) {
            ::close(dirFd);
            return false;
        }
    } else if (errno != ENOENT) {
        ::close(dirFd);
        return false;
    }

    const int tmpFd = ::openat(dirFd, tmpLeaf.c_str(),
                               O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (tmpFd < 0) {
        ::close(dirFd);
        return false;
    }

    uint64_t written = 0;
    auto writeAll = [&](const void* ptr, size_t bytes) -> bool {
        const uint8_t* p = static_cast<const uint8_t*>(ptr);
        size_t rem = bytes;
        while (rem > 0) {
            const ssize_t n = ::write(tmpFd, p, rem);
            if (n < 0) {
                if (errno == EINTR) continue;
                return false;
            }
            if (n == 0) return false;
            p += static_cast<size_t>(n);
            rem -= static_cast<size_t>(n);
            written += static_cast<uint64_t>(n);
        }
        return true;
    };
    auto padTo = [&](uint64_t target) -> bool {
        if (written > target) return false;
        static const uint8_t kZeros[8] = {0, 0, 0, 0, 0, 0, 0, 0};
        while (written < target) {
            const size_t chunk = static_cast<size_t>(std::min<uint64_t>(8ULL, target - written));
            if (!writeAll(kZeros, chunk)) return false;
        }
        return true;
    };
    auto writeSection = [&](uint64_t offset, const void* ptr, size_t bytes) -> bool {
        if (!padTo(offset)) return false;
        return bytes == 0 || writeAll(ptr, bytes);
    };

    bool ok = writeAll(&hdr, sizeof(hdr)) &&
        writeSection(hdr.uniqueFilesOffset, input.uniqueFiles.data(), input.uniqueFiles.size() * sizeof(MmapFileRec)) &&
        writeSection(hdr.chunksOffset, input.chunks.data(), input.chunks.size() * sizeof(MmapChunkRec)) &&
        writeSection(hdr.termsOffset, input.terms.data(), input.terms.size() * sizeof(MmapTermRec)) &&
        writeSection(hdr.postingsOffset, input.postings.data(), input.postings.size() * sizeof(MmapPostingRec)) &&
        writeSection(hdr.sourcesOffset, input.sources.data(), input.sources.size() * sizeof(MmapSourceRec)) &&
        writeSection(hdr.hebbianOffset, input.hebbian.data(), input.hebbian.size() * sizeof(MmapHebbianRec)) &&
        (!hdr.hasFlyCodes || writeSection(hdr.flyCodesOffset, sanitizedFly.data(), sanitizedFly.size() * sizeof(MmapFlyRec))) &&
        writeSection(hdr.stringPoolOffset, input.stringPool.data(), input.stringPool.size());

    if (ok && ::fsync(tmpFd) != 0) ok = false;
    struct stat openTmpInfo{}, namedTmpInfo{};
    if (ok && (::fstat(tmpFd, &openTmpInfo) != 0 ||
               ::fstatat(dirFd, tmpLeaf.c_str(), &namedTmpInfo, AT_SYMLINK_NOFOLLOW) != 0 ||
               !S_ISREG(namedTmpInfo.st_mode) ||
               openTmpInfo.st_dev != namedTmpInfo.st_dev ||
               openTmpInfo.st_ino != namedTmpInfo.st_ino)) {
        ok = false;
    }
    if (::close(tmpFd) != 0) ok = false;
    if (ok) {
        if (::fstatat(dirFd, destLeaf.c_str(), &destInfo, AT_SYMLINK_NOFOLLOW) == 0) {
            if (!S_ISREG(destInfo.st_mode)) ok = false;
        } else if (errno != ENOENT) {
            ok = false;
        }
    }
    if (!ok) {
        ::unlinkat(dirFd, tmpLeaf.c_str(), 0);
        ::close(dirFd);
        return false;
    }
    if (::renameat(dirFd, tmpLeaf.c_str(), dirFd, destLeaf.c_str()) != 0) {
        ::unlinkat(dirFd, tmpLeaf.c_str(), 0);
        ::close(dirFd);
        return false;
    }
    ::close(dirFd);
    return true;
#endif
}

} // namespace anisguard_mmap
