#pragma once
// AnisGuard C++17 Core Module: Bidirectional AST Personalized PageRank
// Combines Aider repomap weighted AST edges + HippoRAG bidirectional provenance
// propagation (damping alpha=0.55) over the compact SourceLens projection at
// .agents/library/graph-ppr-v1.tsv. Zero external dependencies (Linux + MinGW).

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <memory>
#include <mutex>
#include <sstream>
#include <string>
#include <string_view>
#include <unordered_map>
#include <unordered_set>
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
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace anisguard_ppr {

namespace fs = std::filesystem;

constexpr uint64_t kMaxGraphTsvBytes = 16ULL * 1024ULL * 1024ULL;

struct DirectedEdge {
    uint32_t to = 0;
    float weight = 0.0f;
};

struct RepoGraphIndex {
    fs::path sidecarPath;
    fs::file_time_type mtime{};
    uint64_t fileSize = 0;
    bool stampPresent = false;
    fs::file_time_type stampMtime{};
    uint64_t stampSize = 0;
    bool loaded = false;
    bool generationVerified = true;
    bool stale = false;
    std::string graphId;
    std::string provenance;
    std::string dbSha256Prefix;
    size_t astEdges = 0;
    size_t cppEdges = 0;
    std::vector<std::string> nodes;
    std::vector<std::vector<std::string>> nodeBaseStemTokens;
    std::unordered_map<std::string, uint32_t> pathToId;
    std::vector<std::vector<DirectedEdge>> outEdges;
    std::vector<float> outWeightSum;
    std::vector<float> hubDamping;
};

inline bool isGraphSidecarSymlink(const fs::path& p) {
#ifdef _WIN32
    const DWORD attrs = ::GetFileAttributesW(p.wstring().c_str());
    return attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_REPARSE_POINT) != 0;
#else
    struct stat st{};
    return ::lstat(p.c_str(), &st) == 0 && S_ISLNK(st.st_mode);
#endif
}

inline void parseGraphHeaderLine(std::string_view line, RepoGraphIndex& out) {
    // Header: # anisguard-graph-ppr-v1\t<graph_id>[\tkey=val...]
    if (line.rfind("# anisguard-graph-ppr-v1\t", 0) != 0) return;
    size_t start = std::string_view("# anisguard-graph-ppr-v1\t").size();
    size_t fieldIdx = 0;
    while (start <= line.size()) {
        size_t end = line.find('\t', start);
        if (end == std::string_view::npos) end = line.size();
        const std::string_view tok = line.substr(start, end - start);
        if (fieldIdx == 0) {
            out.graphId = std::string(tok);
        } else {
            const size_t eq = tok.find('=');
            if (eq != std::string_view::npos) {
                const std::string_view k = tok.substr(0, eq);
                const std::string_view v = tok.substr(eq + 1);
                if (k == "provenance") out.provenance = std::string(v);
                else if (k == "db_sha256") out.dbSha256Prefix = std::string(v);
                else if (k == "ast_edges") {
                    try { out.astEdges = static_cast<size_t>(std::stoull(std::string(v))); } catch (...) {}
                } else if (k == "cpp_edges") {
                    try { out.cppEdges = static_cast<size_t>(std::stoull(std::string(v))); } catch (...) {}
                }
            }
        }
        ++fieldIdx;
        if (end >= line.size()) break;
        start = end + 1;
    }
}

inline std::string readExpectedGraphGenerationId(
    const fs::path& stampPath,
    bool& present,
    fs::file_time_type& stampMtime,
    uint64_t& stampSize
) {
    present = false;
    stampSize = 0;
    if (isGraphSidecarSymlink(stampPath)) return {};
    std::error_code ec;
    const fs::file_status st = fs::symlink_status(stampPath, ec);
    if (ec || fs::is_symlink(st) || !fs::is_regular_file(st)) return {};
    const uint64_t sz = static_cast<uint64_t>(fs::file_size(stampPath, ec));
    if (ec || sz == 0 || sz > 65536ULL) return {};
    const auto mt = fs::last_write_time(stampPath, ec);
    if (ec) return {};
    present = true;
    stampMtime = mt;
    stampSize = sz;
    std::ifstream in(stampPath, std::ios::binary);
    if (!in) return {};
    std::string body(static_cast<size_t>(sz), '\0');
    in.read(body.data(), static_cast<std::streamsize>(body.size()));
    const std::streamsize got = in.gcount();
    if (got <= 0) return {};
    body.resize(static_cast<size_t>(got));
    const size_t keyPos = body.find("\"graph_id\"");
    if (keyPos == std::string::npos) return {};
    const size_t colon = body.find(':', keyPos + 10);
    if (colon == std::string::npos) return {};
    const size_t q1 = body.find('"', colon + 1);
    if (q1 == std::string::npos) return {};
    const size_t q2 = body.find('"', q1 + 1);
    if (q2 == std::string::npos || q2 <= q1 + 1) return {};
    return body.substr(q1 + 1, q2 - q1 - 1);
}

inline std::shared_ptr<const RepoGraphIndex> loadRepoGraphIndex(const fs::path& repositoryRoot) {
    static std::mutex cacheMu;
    static std::shared_ptr<const RepoGraphIndex> cachedGraph;
    static const auto emptyGraph = std::make_shared<const RepoGraphIndex>();

    if (repositoryRoot.empty()) return emptyGraph;
    const fs::path sidecar = repositoryRoot / ".agents" / "library" / "graph-ppr-v1.tsv";
    const fs::path stampPath = repositoryRoot / ".agents" / "library" / "graph-ppr-generation-v1.json";
    if (isGraphSidecarSymlink(sidecar)) return emptyGraph;
    std::error_code ec;
    const fs::file_status st = fs::symlink_status(sidecar, ec);
    if (ec || fs::is_symlink(st) || !fs::is_regular_file(st)) return emptyGraph;
    const uint64_t fsize = static_cast<uint64_t>(fs::file_size(sidecar, ec));
    if (ec || fsize == 0 || fsize > kMaxGraphTsvBytes) return emptyGraph;
    const auto mtime = fs::last_write_time(sidecar, ec);
    if (ec) return emptyGraph;

    // Stat stampPath first so warm cache hits avoid opening/reading the JSON file on every query.
    bool stampPresent = false;
    fs::file_time_type stampMtime{};
    uint64_t stampSize = 0;
    if (!isGraphSidecarSymlink(stampPath)) {
        std::error_code sec;
        const fs::file_status sst = fs::symlink_status(stampPath, sec);
        if (!sec && !fs::is_symlink(sst) && fs::is_regular_file(sst)) {
            const uint64_t ssz = static_cast<uint64_t>(fs::file_size(stampPath, sec));
            if (!sec && ssz > 0 && ssz <= 65536ULL) {
                const auto smt = fs::last_write_time(stampPath, sec);
                if (!sec) {
                    stampPresent = true;
                    stampMtime = smt;
                    stampSize = ssz;
                }
            }
        }
    }

    {
        std::lock_guard<std::mutex> lock(cacheMu);
        if (cachedGraph && cachedGraph->loaded &&
            cachedGraph->sidecarPath == sidecar &&
            cachedGraph->mtime == mtime &&
            cachedGraph->fileSize == fsize &&
            cachedGraph->stampPresent == stampPresent &&
            (!stampPresent || (cachedGraph->stampMtime == stampMtime && cachedGraph->stampSize == stampSize))) {
            return cachedGraph;
        }
    }

    std::string expectedGraphId;
    if (stampPresent) {
        expectedGraphId = readExpectedGraphGenerationId(
            stampPath, stampPresent, stampMtime, stampSize
        );
    }

    auto fresh = std::make_shared<RepoGraphIndex>();
    fresh->sidecarPath = sidecar;
    fresh->mtime = mtime;
    fresh->fileSize = fsize;
    fresh->stampPresent = stampPresent;
    fresh->stampMtime = stampMtime;
    fresh->stampSize = stampSize;

    std::ifstream in(sidecar, std::ios::binary);
    if (!in) return emptyGraph;

    auto internNode = [&](const std::string& relPath) -> uint32_t {
        const auto it = fresh->pathToId.find(relPath);
        if (it != fresh->pathToId.end()) return it->second;
        const uint32_t id = static_cast<uint32_t>(fresh->nodes.size());
        fresh->nodes.push_back(relPath);
        const size_t slash = relPath.find_last_of("/\\");
        const std::string_view fname = (slash == std::string::npos)
            ? std::string_view(relPath)
            : std::string_view(relPath).substr(slash + 1);
        const size_t dot = fname.find_last_of('.');
        const std::string_view stem = (dot == std::string_view::npos || dot == 0)
            ? fname
            : fname.substr(0, dot);
        std::vector<std::string> stemToks;
        std::string cur;
        for (size_t ci = 0; ci < stem.size(); ++ci) {
            const unsigned char c = static_cast<unsigned char>(stem[ci]);
            if (std::isalnum(c)) {
                if (std::isupper(c) && !cur.empty() &&
                    std::islower(static_cast<unsigned char>(stem[ci - 1]))) {
                    if (cur.size() >= 2) stemToks.push_back(cur);
                    cur.clear();
                }
                cur.push_back(static_cast<char>(std::tolower(c)));
            } else if (!cur.empty()) {
                if (cur.size() >= 2) stemToks.push_back(cur);
                cur.clear();
            }
        }
        if (cur.size() >= 2) stemToks.push_back(cur);
        fresh->nodeBaseStemTokens.push_back(std::move(stemToks));
        fresh->pathToId.emplace(relPath, id);
        fresh->outEdges.emplace_back();
        return id;
    };

    std::string line;
    size_t edgeRows = 0;
    size_t totalBytesRead = 0;
    bool parsedHeader = false;
    while (std::getline(in, line) && edgeRows < 65536) {
        totalBytesRead += line.size() + 1;
        if (totalBytesRead > kMaxGraphTsvBytes) break;
        if (line.empty() || line.size() > 8192) continue;
        if (line[0] == '#') {
            if (!parsedHeader) {
                parseGraphHeaderLine(line, *fresh);
                parsedHeader = true;
                if (stampPresent && !expectedGraphId.empty() && fresh->graphId != expectedGraphId) {
                    fresh->generationVerified = false;
                    return emptyGraph;
                }
            }
            continue;
        }
        // Fail-closed: if a generation stamp is present, reject a headerless TSV instead of
        // silently bypassing generation verification.
        if (stampPresent && !expectedGraphId.empty() && !parsedHeader) {
            fresh->generationVerified = false;
            return emptyGraph;
        }
        const size_t t1 = line.find('\t');
        if (t1 == std::string::npos) continue;
        const size_t t2 = line.find('\t', t1 + 1);
        if (t2 == std::string::npos) continue;
        const size_t t3 = line.find('\t', t2 + 1);
        if (t3 == std::string::npos) continue;

        const std::string src = line.substr(0, t1);
        const std::string dst = line.substr(t1 + 1, t2 - t1 - 1);
        if (src.empty() || dst.empty() || src == dst) continue;
        float w = 1.0f;
        try {
            w = std::stof(line.substr(t3 + 1));
        } catch (...) {
            w = 1.0f;
        }
        if (!std::isfinite(w) || !(w > 0.0f)) continue;
        w = std::min(w, 12.0f);

        const uint32_t u = internNode(src);
        const uint32_t v = internNode(dst);
        // Bidirectional provenance edges (HippoRAG pattern):
        // forward (caller/importer -> callee/imported) = 1.0 * w
        // reverse (callee/imported -> caller/importer) = 0.75 * w
        fresh->outEdges[u].push_back({v, w});
        fresh->outEdges[v].push_back({u, w * 0.75f});
        ++edgeRows;
    }

    const size_t n = fresh->nodes.size();
    fresh->outWeightSum.assign(n, 0.0f);
    fresh->hubDamping.assign(n, 1.0f);
    for (size_t u = 0; u < n; ++u) {
        float sum = 0.0f;
        for (const auto& e : fresh->outEdges[u]) sum += e.weight;
        fresh->outWeightSum[u] = sum;
        // Gently damp ultra-high-degree hub files so specific architectural neighbors shine.
        const double deg = static_cast<double>(fresh->outEdges[u].size());
        fresh->hubDamping[u] = static_cast<float>(1.0 / std::log2(3.0 + deg * 0.25));
    }
    fresh->loaded = !fresh->nodes.empty();
    // Detect stale PPR projections when repository.sqlite3 was rebuilt significantly
    // later than graph-ppr-v1.tsv (or when ANISGUARD_PPR_MAX_AGE_SEC is exceeded).
    {
        std::error_code dbEc;
        const fs::path dbPath = repositoryRoot / ".agents" / "library" / "repository.sqlite3";
        if (fs::is_regular_file(dbPath, dbEc) && !dbEc && !isGraphSidecarSymlink(dbPath)) {
            const auto dbMtime = fs::last_write_time(dbPath, dbEc);
            if (!dbEc && dbMtime > mtime + std::chrono::seconds(5)) {
                fresh->stale = true;
            }
        }
        if (const char* maxAgeRaw = std::getenv("ANISGUARD_PPR_MAX_AGE_SEC")) {
            try {
                const long long maxAgeSec = std::stoll(maxAgeRaw);
                if (maxAgeSec > 0) {
                    const auto age = fs::file_time_type::clock::now() - mtime;
                    if (age > std::chrono::seconds(maxAgeSec)) {
                        fresh->stale = true;
                    }
                }
            } catch (...) {}
        }
    }
    {
        std::lock_guard<std::mutex> lock(cacheMu);
        cachedGraph = fresh;
    }
    return fresh;
}

inline std::unordered_map<std::string, double> computePersonalizedPageRank(
    const RepoGraphIndex& graph,
    const std::unordered_map<std::string, double>& seedWeights,
    double damping = 0.55,
    size_t iterations = 14
) {
    std::unordered_map<std::string, double> scores;
    if (!graph.loaded || graph.nodes.empty() || seedWeights.empty()) return scores;

    const size_t n = graph.nodes.size();
    std::vector<double> teleport(n, 0.0);
    double totalSeed = 0.0;
    for (const auto& kv : seedWeights) {
        if (!std::isfinite(kv.second) || !(kv.second > 0.0)) continue;
        const auto it = graph.pathToId.find(kv.first);
        if (it == graph.pathToId.end()) continue;
        const double capped = std::min(kv.second, 1e12);
        teleport[it->second] += capped;
        totalSeed += capped;
    }
    if (!std::isfinite(totalSeed) || !(totalSeed > 0.0)) return scores;
    for (double& p : teleport) p /= totalSeed;

    std::vector<double> rank = teleport;
    std::vector<double> next(n, 0.0);

    for (size_t iter = 0; iter < iterations; ++iter) {
        std::fill(next.begin(), next.end(), 0.0);
        double danglingMass = 0.0;
        for (size_t u = 0; u < n; ++u) {
            const double ru = rank[u];
            if (ru <= 1e-12) continue;
            const float outSum = graph.outWeightSum[u];
            if (outSum <= 0.0f) {
                danglingMass += ru;
                continue;
            }
            const double scale = (damping * ru) / static_cast<double>(outSum);
            for (const auto& e : graph.outEdges[u]) {
                next[e.to] += scale * static_cast<double>(e.weight);
            }
        }
        const double teleportScale = (1.0 - damping) + damping * danglingMass;
        double delta = 0.0;
        for (size_t u = 0; u < n; ++u) {
            next[u] += teleportScale * teleport[u];
            delta += std::abs(next[u] - rank[u]);
        }
        rank.swap(next);
        if (delta < 1e-5) break;
    }

    // Apply mild hub damping and normalize to [0, 1].
    double maxVal = 0.0;
    std::vector<double> adjusted(n, 0.0);
    for (size_t u = 0; u < n; ++u) {
        adjusted[u] = rank[u] * static_cast<double>(graph.hubDamping[u]);
        if (adjusted[u] > maxVal) maxVal = adjusted[u];
    }
    if (!(maxVal > 0.0)) return scores;

    const double staleScale = graph.stale ? 0.5 : 1.0;
    scores.reserve(std::min<size_t>(n, 256));
    for (size_t u = 0; u < n; ++u) {
        const double norm = (adjusted[u] / maxVal) * staleScale;
        if (norm >= 0.015) {
            scores.emplace(graph.nodes[u], norm);
        }
    }
    return scores;
}

} // namespace anisguard_ppr
