// AnisGuard Native Dense Semantic Clustering & Random Indexing Engine
// Deterministic 64-dimensional vector projection and spherical community clustering.
// Zero external dependencies; 100% portable C++17 for Linux and Windows.
#ifndef ANISGUARD_DENSE_SEMANTIC_CLUSTERING_HPP
#define ANISGUARD_DENSE_SEMANTIC_CLUSTERING_HPP

#include <array>
#include <cmath>
#include <cstdint>
#include <map>
#include <string>
#include <vector>
#include <algorithm>

namespace anisguard_dense {

constexpr size_t kDenseVectorDim = 64;

struct DenseVector {
    std::array<double, kDenseVectorDim> v{};

    DenseVector() {
        v.fill(0.0);
    }

    void addScaled(const DenseVector& other, double scale) {
        for (size_t i = 0; i < kDenseVectorDim; ++i) {
            v[i] += other.v[i] * scale;
        }
    }

    double norm() const {
        double sum = 0.0;
        for (double val : v) {
            sum += val * val;
        }
        return std::sqrt(sum);
    }

    void normalize() {
        double n = norm();
        if (n > 1e-9) {
            double inv = 1.0 / n;
            for (double& val : v) {
                val *= inv;
            }
        }
    }

    double dot(const DenseVector& other) const {
        double d = 0.0;
        for (size_t i = 0; i < kDenseVectorDim; ++i) {
            d += v[i] * other.v[i];
        }
        return d;
    }

    double cosineSimilarity(const DenseVector& other) const {
        double n1 = norm();
        double n2 = other.norm();
        if (n1 < 1e-9 || n2 < 1e-9) return 0.0;
        return dot(other) / (n1 * n2);
    }
};

// Deterministic FNV-1a 64-bit hash
inline uint64_t hashString(const std::string& str) {
    uint64_t hash = 14695981039346656037ULL;
    for (char c : str) {
        hash ^= static_cast<uint64_t>(static_cast<unsigned char>(c));
        hash *= 1099511628211ULL;
    }
    return hash;
}

// Deterministic Random Indexing ternary projection vector
// 4 non-zero dimensions (two +1, two -1) in 64-D space
inline DenseVector tokenRandomProjection(const std::string& token) {
    DenseVector vec;
    uint64_t h1 = hashString(token);
    uint64_t h2 = hashString(token + "_salt_secondary");

    size_t pos1 = h1 % kDenseVectorDim;
    size_t pos2 = (h1 >> 8) % kDenseVectorDim;
    size_t neg1 = h2 % kDenseVectorDim;
    size_t neg2 = (h2 >> 8) % kDenseVectorDim;

    vec.v[pos1] += 1.0;
    vec.v[pos2] += 1.0;
    vec.v[neg1] -= 1.0;
    vec.v[neg2] -= 1.0;
    vec.normalize();
    return vec;
}

// Compute dense embedding vector for a tokenized chunk
inline DenseVector computeChunkEmbedding(
    const std::vector<std::string>& tokens,
    const std::map<std::string, double>& idf
) {
    DenseVector chunkVec;
    std::map<std::string, double> tf;
    for (const auto& t : tokens) {
        tf[t] += 1.0;
    }

    for (const auto& pair : tf) {
        double weight = pair.second;
        auto it = idf.find(pair.first);
        if (it != idf.end()) {
            weight *= it->second;
        }
        DenseVector tokenVec = tokenRandomProjection(pair.first);
        chunkVec.addScaled(tokenVec, weight);
    }

    chunkVec.normalize();
    return chunkVec;
}

// Compute dense embedding vector for query tokens
inline DenseVector computeQueryEmbedding(
    const std::vector<std::string>& queryTokens,
    const std::map<std::string, double>& idf
) {
    DenseVector queryVec;
    for (const auto& q : queryTokens) {
        double weight = 1.0;
        auto it = idf.find(q);
        if (it != idf.end()) {
            weight = it->second;
        }
        DenseVector tokenVec = tokenRandomProjection(q);
        queryVec.addScaled(tokenVec, weight);
    }
    queryVec.normalize();
    return queryVec;
}

struct DenseSemanticCluster {
    size_t clusterId = 0;
    DenseVector centroid;
    DenseVector centroidSum;
    size_t memberCount = 0;
    std::vector<size_t> chunkIndices;
};

// Fast spherical cosine clustering into K cohesive semantic clusters
inline std::vector<DenseSemanticCluster> clusterChunksByDenseSimilarity(
    const std::vector<DenseVector>& chunkVectors,
    const std::vector<size_t>& candidateChunkIds,
    double similarityThreshold = 0.55,
    size_t maxClusters = 16
) {
    std::vector<DenseSemanticCluster> clusters;
    auto addMember = [](DenseSemanticCluster& cluster, const DenseVector& vector,
                        size_t docId) {
        cluster.centroidSum.addScaled(vector, 1.0);
        ++cluster.memberCount;
        cluster.centroid = cluster.centroidSum;
        cluster.centroid.normalize();
        cluster.chunkIndices.push_back(docId);
    };

    for (size_t docId : candidateChunkIds) {
        if (docId >= chunkVectors.size()) continue;
        const auto& cVec = chunkVectors[docId];

        int bestClusterIdx = -1;
        double bestSim = -1.0;

        for (size_t k = 0; k < clusters.size(); ++k) {
            double sim = cVec.cosineSimilarity(clusters[k].centroid);
            if (sim > bestSim) {
                bestSim = sim;
                bestClusterIdx = static_cast<int>(k);
            }
        }

        if (bestClusterIdx >= 0 && bestSim >= similarityThreshold) {
            auto& target = clusters[static_cast<size_t>(bestClusterIdx)];
            addMember(target, cVec, docId);
        } else if (clusters.size() < maxClusters) {
            DenseSemanticCluster newCluster;
            newCluster.clusterId = clusters.size() + 1;
            addMember(newCluster, cVec, docId);
            clusters.push_back(newCluster);
        } else if (!clusters.empty()) {
            // Capacity fallback remains part of the same centroid history.
            const size_t target = bestClusterIdx >= 0
                ? static_cast<size_t>(bestClusterIdx) : 0;
            addMember(clusters[target], cVec, docId);
        }
    }

    return clusters;
}

} // namespace anisguard_dense

#endif // ANISGUARD_DENSE_SEMANTIC_CLUSTERING_HPP
