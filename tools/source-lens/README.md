# Source Lens

Select a project in AnisGuard and open **Source Lens** to inspect a compiled
artifact inside that workspace. The Linux workbench uses the optional local
REA, Ghidra and JDK runtime. Open the artifact, choose a function, and follow
its callers, callees and typed references. The console shows pseudocode,
assembly, control-flow blocks, strings, memory and the artifact SHA-256.
Source Map and Project Map remain available separately.

For a large x86-64 ELF executable or shared library, enter its exact raw
symbol in **ELF symbol** and choose **Analyze function**. This mode uses the
symbol's recorded extent to run a bounded Ghidra analysis and opens the result
directly. `nm --defined-only` can list raw symbols on Linux. The selected
function view contains pseudocode and decoded instructions. Whole-artifact
references, strings and memory coverage are unavailable in this mode. For
recovered-code export, open the artifact with the symbol field blank and use
the full analysis path.

Use **Review recovered pseudocode** to select the displayed function, or use
the component form to choose available source files. Confirm permission and
record its basis, the upstream revision, dependencies, destination and intended
verification. You can include a license name and notice files as optional
provenance. Export stages the exact reviewed bytes and provenance in a private
ZIP in the selected workspace. Recovered pseudocode is an approximation.
The destination and its behavior are reviewed separately. Inspect artifacts
you are authorized to analyze. Ghidra runs with the permissions of the local user.

The source analyzer described below provides the separate map and
multi-language source investigation workflow.

Source Lens parses JavaScript, TypeScript, C++ (including headers), Rust and
Python as data. It does not import or execute target code, run a build, install
target dependencies, fetch source maps or start application/binary providers.

That describes the bounded analyzer. An optional full upstream REA 7.1.0 runtime
now lives in `engines/rea`, pinned independently with a lockfile and notices.
From the repository root, `./scripts/source-lens.sh rea --help` accesses it;
`./scripts/source-lens.sh rea mcp` starts its on-demand stdio MCP server.
This branch has upstream command effects and separate resource controls.
`npm run test:rea` runs its focused integration checks.
The local Ghidra/JDK installation is also qualified on one owned Windows DLL
function rebuilt on Linux; `npm run test:ghidra` repeats that finite check.

Version 0.1.0 was independently authored and did not copy REA. Version 0.2.0
reuses the MIT-licensed static application-source extractor from
[REA](https://github.com/morluto/rea) at commit
`e55ef7213515ba204c3d88a4487b4ee6a2773b06`. Its 73-file dependency closure is
preserved unchanged with licence and hashes. Independently authored native
adapters use pinned Tree-sitter WASM grammars. See `UPSTREAM_PROVENANCE.json`,
`THIRD_PARTY_NOTICES.md` and `licenses/`.

Build and check on Node 22.19 or newer within Node 22, or Node 24.11 or newer
(`^22.19.0 || >=24.11.0`, matching the pinned Babel dependencies):

```sh
npm ci --ignore-scripts
npm run build
npm test
node dist/cli.js --workspace /absolute/workspace --path src
```

This standalone local copy provides `analyzeWorkspace(root, options)` and the
`source-lens` executable. From the repository root, run
`./scripts/source-lens.sh --workspace /absolute/source-checkout --path src`.
The adapter and vendored extractor are preserved from the local source package;
The development-only `LOCAL_PORT_PROVENANCE.json` records the transfer receipt,
local packaging changes, dependency reconstruction and retained upstream
identities; it is omitted from portable release archives.
Schema version 1 retains existing fields and adds language/parser identity,
declarations/calls and application evidence.

### Source modules

| Files in `src/` | Role |
|---|---|
| `index.ts`, `types.ts`, `cli.ts` | Bounded workspace analysis, its report types and its command-line entry point. |
| `languages.ts`, `parser-worker.ts` | Select the parser for each language and run bounded parsing in a worker. |
| `native-parser.ts`, `structural-parser.ts`, `rea-analysis.ts` | Extract facts with Tree-sitter, structural lexing, or the vendored REA JavaScript and TypeScript extractor. |
| `resolve.ts`, `cargo.ts` | Resolve observed file dependencies and plan Rust modules from Cargo manifests without running a build. |
| `graph.ts`, `graph-native.ts`, `graph-types.ts`, `graph-cli.ts` | Build the hierarchical symbol and file graph, supply native-language edges, define graph records and expose the graph command. |
| `labels.ts` | Produce bounded display labels for analysis results. |

Each source row has its exact SHA-256, bytes, line-addressed facts, parse-error
count and clipping counters. Language summaries distinguish inventoried, parsed
and returned files and name observed unsupported source extensions. Reports
always declare partial coverage and `runtimeVerified: false`.

JS/TS analysis adds REA's binding-aware Electron IPC channels, windows/preloads,
contextBridge APIs, utility processes, native-addon references, endpoints,
storage mechanisms, bundle module identities and source-map references.
Only named evidence is returned: source expressions, inline map contents, stored
values and arbitrary object bodies are withheld; URL credentials and queries
are removed. Generic signals remain lexical when no REA category/binding
identity accompanies them. Duplicate parser evidence at the same occurrence is
enriched into one record.

Native adapters expose includes/imports/uses/modules, declarations and calls;
Python relative levels and Rust explicit paths remain visible. Comments and
strings do not become executable facts. Conditional source remains conditional.
Observed paths resolve only against selected, parsed files. Ambiguous,
absolute, computed and out-of-scope candidates remain unresolved. These paths
are file evidence, never compiler symbol binding or runtime loading. C++ include
search/preprocessing, Rust cfg/macros/Cargo target selection, Python sys.path
and dynamic imports need additional evidence.

The host owns the workspace root. Callers may choose a relative subtree and
lower these ceilings: 512 files, 20,000 entries, depth 16, 512 KiB per file,
8 MiB read bytes plus one overflow-detection byte, 80,000 visited/pending nodes
per syntax-tree extraction/preflight, 2,000 report facts, 64 KiB compact JSON
and ten seconds. REA runs additional cooperative analysis passes under a
separate bounded step allowance and the same deadline; `inspectedSteps` counts
resumptions, not AST nodes. The worker's 96 MiB old-generation heap ceiling
covers JavaScript heap, not WASM memory or total RSS. Tree construction precedes
traversal limits; input size and worker termination bound that phase. Filesystem
calls are cooperative, not preemptible. These controls are not an OS sandbox.

Output clipping retains useful fact prefixes instead of erasing all facts from
an oversized file. File, fact and language omissions are explicit. Errors after
clipped traversal are a lower bound; suppressed-fact counts cover discovered
facts rather than unvisited syntax. Empty findings from a failed, limited or
omitted analysis never establish absence.

Hidden/state/dependency/build paths and symlinks are excluded, including direct
selections. Non-regular, binary and changing files are skipped. Real-path,
no-follow and inode checks reduce races; hostile same-user replacement, mounts
and hard links require OS isolation. Inventory is bounded and filesystem
ordered. Hashes identify observed bytes, not a frozen repository snapshot.

The bounded API does not reproduce REA's full investigation workflows,
semantic cross-file call graphs/IPC pairing, decoded map coordinates,
return-shape reconstruction, binary decompilers or runtime providers. The
candidate's capability matrix records those gaps. Static findings and passing
tests do not establish that a target feature works or that an application is
secure. Inspection requires authority to read selected source; this package
grants no rights to target repositories.

## Hierarchical source graph

```sh
node tools/source-lens/dist/graph-cli.js --workspace /absolute/workspace
node tools/source-lens/dist/graph-cli.js --workspace /absolute/workspace --path src
```

The graph command emits one bounded JSON document on stdout and errors on stderr.
It never executes target source, loads target configuration/dependencies, writes
into the inspected workspace, starts workers, or calls model/provider services.
The original bounded CLI/API and full REA command retain their separate behavior.

The graph uses TypeScript's real AST and binding checker for JavaScript/TypeScript,
and the pinned Tree-sitter grammars for C++, Rust and Python. File and symbol
nodes carry SHA-256 source identity and inclusive source lines. `parent` follows
actual declaration ancestry, including nested functions/classes; `file_id`
always identifies the owning file. Anonymous functions/closures get source-located
symbols. Static import and uniquely resolved call edges carry their own evidence.
Native scopes preserve shadowing; overloaded, ambiguous, computed, missing and
unobserved bindings remain in `unresolved`. These are static source relationships;
they do not establish runtime execution order, control flow, or feature correctness.
Native compilation, overload selection, macros, cfg, Python dynamic behavior,
and target-specific TypeScript configuration are outside the binding claim.

`http_clients` comes from actual unshadowed `fetch` call syntax with a literal
local URL and a known method. Query text is removed. A template is usable only
when its literal head contains the complete path and begins the query before
the first interpolation. Unknown path/method values stay unresolved.

The dedicated graph profile inventories before parsing and gives each file its
own allowance: 1,024 read/parsed source files, an inventory of up to 4,096 source
file paths plus major-directory counts, 40,000 directory entries, depth 24, 512 KiB per
file, 32 MiB total source, 160,000 AST nodes, 1,600 symbols and 2,400 calls per file.
Global caps are 40,000 graph nodes, 60,000 edges, 30,000 unresolved observations,
24 MiB JSON, and a cooperative 45-second deadline. CLI options named after these
limits may lower ceilings. `maxNodes` must still hold `maxFiles` file nodes.
The per-file counters and global omissions are explicit. Clipped declarations
disable call binding for that file. Output clipping retains the bounded inventory
and counts dropped relations/symbols; a cap too small for the inventory fails.
Input-size checks bound tree construction; this is not an OS resource sandbox.
An exhausted parsed-file budget preserves later inventory rows as `file-limit`
instead of losing the later modules; their source must be inspected with a narrower
`--path` before symbols or source bindings can be established.

Hidden, private memory/secrets, dependencies, build/target/vendor/download and
reference-source trees and symlinks are excluded, including direct selections.
A root scan also omits test, tools, research and draft directories at every depth
so the product map is not dominated by fixtures or copied/generated analyzers.
Explicit `--path` may inspect those latter directories when authorized. The root
scan's omissions are declared in coverage. Unsupported extensions are counted.
Unread source rows remain in `source_manifest` with an empty hash and explicit
status; they never become graph nodes with a fabricated source identity.

Run the focused graph regressions with `node --test tests/graph.test.cjs` after
building. The graph projection was authored locally; the transferred source,
tests, grammar notices and 73-file REA extractor remain hash-preserved.
