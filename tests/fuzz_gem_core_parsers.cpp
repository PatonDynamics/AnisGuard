// AnisGuard C++17 libFuzzer Harness for Untrusted Parsers (Expanded Phase 4)
// Build with:
//   clang++ -std=c++17 -O1 -g -fsanitize=fuzzer,address,undefined -fno-omit-frame-pointer \
//     tests/fuzz_gem_core_parsers.cpp -o /tmp/fuzz_gem_core
//
// Fuzzes 10 distinct untrusted parser & wire surfaces:
//   0: AGMMAP01 binary mmap index parser (aligned + intentionally unaligned +1 buffers)
//   1: Compiled tier-routing circuit JSON/DAG parser + SHA-256 + posterior evaluator
//   2: Tier cue/intent extractor (extractTierEvidence)
//   3: Base64 1024-bit FlyHash decoder/encoder + Hamming similarity
//   4: Bi-temporal timestamp expiration parser (isBiTemporalExpired)
//   5: MCP wire JSON UTF-8 escaper + tool catalog parser + discover response builder
//   6: PDGD weight array & memory_factors JSON parsers + schema_version gate
//   7: HeLa V2 state file parser (parseHeLaStateFromBuffer — int64/double/hex/bounds)
//   8: BoundedJsonObject + topLevelJsonStringField + prompt injection scanner (isPoisoned)
//   9: FlyHash tokenizer/WTA encoder + bounded Damerau-Levenshtein + query focus

#include <array>
#include <cstdint>
#include <ctime>
#include <map>
#include <string>
#include <string_view>
#include <vector>

#define GEM_CORE_TEST
#include "../gem-core.cpp"

extern "C" int LLVMFuzzerTestOneInput(const uint8_t* data, size_t size) {
    if (!data || size < 2) return 0;
    const uint8_t selector = data[0] % 10U;
    const uint8_t* payload = data + 1;
    const size_t len = size - 1;
    const std::string_view sv(reinterpret_cast<const char*>(payload), len);

    switch (selector) {
        case 0: {
            // Test both raw buffer and explicitly misaligned (+1) buffer
            anisguard_mmap::MmapIndexView view;
            if (view.bindUnownedBuffer(payload, len)) {
                (void)view.findTerm("gem-core");
                (void)view.lowerBoundChar('a');
                if (view.numChunks() > 0) {
                    (void)view.chunkContent(0);
                    (void)view.copyFlyCode(0);
                }
            }
            if (len > 1) {
                anisguard_mmap::MmapIndexView unaligned;
                (void)unaligned.bindUnownedBuffer(payload + 1, len - 1);
            }
            break;
        }
        case 1: {
            anisguard_circuit::CompiledTierCircuit circuit;
            if (anisguard_circuit::parseCompiledTierCircuitJson(sv, circuit)) {
                anisguard_circuit::TierPosteriors out;
                const auto ev = anisguard_circuit::extractTierEvidence(
                    "fix gem-core.cpp history global architecture");
                (void)anisguard_circuit::evaluateCircuitPosteriors(circuit, ev, out);
            }
            break;
        }
        case 2: {
            const size_t split = len / 2;
            (void)anisguard_circuit::extractTierEvidence(
                sv.substr(0, split), sv.substr(split));
            break;
        }
        case 3: {
            anisguard_flyhash::FlyCode a, b;
            if (anisguard_flyhash::decodeFlyCodeBase64(sv, a)) {
                const std::string re = anisguard_flyhash::encodeFlyCodeBase64(a);
                (void)anisguard_flyhash::decodeFlyCodeBase64(re, b);
                (void)anisguard_flyhash::flySimilarity(a, b);
            }
            break;
        }
        case 4: {
            const std::string ts(sv);
            (void)isBiTemporalExpired(ts);
            break;
        }
        case 5: {
            const std::string s(sv);
            const std::string escaped = anisguard_mcp::escapeJsonString(s);
            (void)anisguard_mcp::extractShallowString(s, "name");
            const auto entries = anisguard_mcp::parseMcpToolCatalogEntries(s);
            if (!entries.empty()) {
                (void)anisguard_mcp::handleDiscoverAnisguardTools(
                    entries, "memory", "all", 5, true);
            }
            (void)escaped;
            break;
        }
        case 6: {
            const std::string body(sv);
            std::array<double, anisguard_v3::kFeatureDim> weights{};
            (void)anisguard_v3::parsePdgdWeightsArray(body, weights);
            (void)anisguard_v3::isCompatibleSchemaVersion(body);
            (void)anisguard_v3::parseJsonNonNegIntField(body, "pdgd_updates");
            (void)anisguard_v3::parseJsonDoubleField(
                body, "pdgd_prior_strength", 8.0, 1.0, 32.0);
            break;
        }
        case 7: {
            HeLaState state;
            std::string err;
            (void)parseHeLaStateFromBuffer(sv, state, err);
            break;
        }
        case 8: {
            const std::string s(sv);
            std::map<std::string, std::string> fields;
            (void)BoundedJsonObject(s).parse(fields);
            (void)topLevelJsonStringField(s, "method");
            (void)topLevelJsonStringField(s, "repo_scope");
            (void)isPoisoned(s);
            break;
        }
        case 9: {
            const size_t split = len / 2;
            const std::string a(sv.substr(0, split));
            const std::string b(sv.substr(split));
            (void)boundedDamerauLevenshtein(a, b, 2);
            const auto toks = tokenize(a);
            if (!toks.empty()) {
                std::map<std::string, double> emptyIdf;
                const auto code = anisguard_flyhash::encodeTokensAndTrigrams(
                    toks, emptyIdf, b, 64);
                (void)anisguard_flyhash::encodeFlyCodeBase64(code);
            }
            break;
        }
        default:
            break;
    }
    return 0;
}
