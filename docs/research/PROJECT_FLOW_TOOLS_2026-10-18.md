# Project-flow tooling decision — 18 October 2026

The owner needs a visual learning and coding aid: major modules, smaller source
connections and evidence that helps improve function. This tranche delivers a
local source explorer. Live liaison/client/memory status belongs to later T712
acceptance and must not be inferred from source arrows.

## Research and choice

These GitHub star counts were observed on 18 October 2026 in Harborport. They
measure popularity, not engineering quality. This is a focused comparison of
eight relevant projects, not a proof of the best tool on all of GitHub.

| Project | Stars observed | Reuse terms reviewed | Role and fit here |
| --- | ---: | --- | --- |
| [Mermaid](https://github.com/mermaid-js/mermaid) | 90,724 | MIT | Text-based diagrams; useful for explanations, needs a separate source analyser |
| [GitNexus](https://github.com/abhigyanpatwari/GitNexus) | 47,927 | PolyForm Noncommercial 1.0.0 | Code graph comparator; excluded from unrestricted code reuse |
| [React Flow / xyflow](https://github.com/xyflow/xyflow) | 38,700 | MIT core | Rich node editor; requires React or Svelte integration in this plain-JS application |
| [D2](https://github.com/d2lang/d2) | 25,624 | MPL 2.0 | Architecture diagram language; authoring is separate from source extraction |
| [GitDiagram](https://github.com/ahmedkhaleel2004/gitdiagram) | 18,297 | MIT | Automatic repository diagrams; reviewed setup adds hosted services and model providers |
| [Cytoscape.js](https://github.com/cytoscape/cytoscape.js) | 11,238 | MIT | Selected graph renderer: plain JavaScript, graph operations, local bundle, no runtime dependencies |
| [LikeC4](https://github.com/likec4/likec4) | 5,897 | MIT | Strong authored architecture views; not an established arbitrary-source extractor |
| [CodeCharta](https://github.com/MaibornWolff/codecharta) | 552 | BSD 3-Clause | Code metrics/city visualisation; a different primary view from the required dependency explorer |

The selected renderer is Cytoscape.js **3.34.4**, stable release commit
`e394aa858b0699a67be8f9ab426823ae1aae7813`. The default branch was an unstable
snapshot and was not adopted. The upstream minified bundle is unmodified, served
locally and loaded when the owner opens the flow map. Its full MIT notice and
hash provenance are adjacent in `ui/vendor/cytoscape/`. No paid React Flow Pro
examples or GitNexus code were copied.

[Cytoscape's official documentation](https://js.cytoscape.org/) establishes its
graph API and runtime shape. The choice also preserves AnisGuard's current
frontend and avoids adding an account, framework migration or cloud dependency.
It does not give the renderer responsibility for discovering code structure.

## Source Lens was actually used

The strongest existing local setup was found in Developer: the same multilingual
bounded core as Super Pleb, a standalone pinned package, full REA 6.5.0 and
optional Ghidra/JDK tooling. That setup was copied into `tools/source-lens/`
with source/notices preserved. Wrappers derive this application's root. There
is no continuing dependency on a Developer source directory.

The automatic flow profile is a separate local adapter over TypeScript AST and
Tree-sitter facts. It preserves the existing bounded and REA profiles. Source
links use path/line/hash provenance, conservative static binding and explicit
unresolved facts. C++, Rust and Python are included rather than silently omitted.

The following real Source Lens graph scans ran against pinned, safely extracted
public source capsules. Target source was parsed, never installed or executed.
The rows cover the named subsets, not their entire repositories.

| Pinned source | Analysed subset | Source files | Nodes | Relations | Unresolved facts |
| --- | --- | ---: | ---: | ---: | ---: |
| Cytoscape.js `e394aa858b0699a67be8f9ab426823ae1aae7813` | `src` | 165 | 2,159 | 2,514 | 5,492 |
| xyflow `654ba5a5e04f3404bc4db2eee88bfa15866d203d` | `packages/react/src` | 128 | 721 | 550 | 1,124 |
| Mermaid `e28fbd9ded0a07ba9569e51be4764c1ad4daa8f6` | `packages/mermaid/src/diagrams/flowchart` | 30 | 676 | 317 | 4,628 |

All three commands completed successfully. Counts reflect the graph adapter at
the recorded scan identity; later regression improvements do not rewrite these
receipts. The scans establish source coverage and a functioning analyser. They
are not benchmark scores, proofs of complete call graphs or a performance
comparison between the products. Framework requirements and reuse terms were
checked in each project's primary metadata and licence, separately from graph
counts.

For this owner workflow, the useful adopted pattern is layered exploration:
module overview, file connections, lexical function/class contents, then source
evidence. The interface bounds each visible graph, preserves an accessible list
and reports analysis gaps. AnisGuard's HTTP adapter additionally joins literal
frontend requests to statically identified Python handlers; it marks those as
source relationships rather than live traffic.

## Reproduction and evidence

Use [the flow-map guide](../PROJECT_FLOW_GUIDE.md) for commands, installation,
limits and platform boundaries. Upstream identity and notices are maintained
in the Source Lens package and Cytoscape vendor directory.

Detailed private transfer, upstream-fetch and scan receipts remain under
`.codex/recovery/20261018T-source-lens-project-map/`: `RESEARCH.json`,
`UPSTREAM_SOURCE_RECEIPT.json`, `PEER_SOURCE_LENS_RESULTS.json`,
`PORT_COPY_RECEIPT.json` and `NATIVE_RUNTIME_QUALIFICATION.json`.
These are supporting evidence, not a second planner or public runtime state.

