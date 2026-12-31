# Explore how a project fits together

Open AnisGuard and choose **SOURCE MAP** in the main header. It opens the
selected project folder, or AnisGuard's own repository when no project is selected.
The existing **Project Map → OPEN FLOW MAP** entry remains available.

You can also bookmark a direct link on the running local app:
`http://127.0.0.1:8488/?view=source-map&dir=<URL-encoded-absolute-project-path>`.
The link opens that project's map without changing your saved project selection.
The header and direct link now open the independent **Source Map** tool, with
the GitDiagram/Mermaid diagram as its primary view. **Project Map** keeps its
file tree and original **OPEN FLOW MAP** explorer. Source Map does not open or
load that tree.

Use **Source graph** to browse modules, files and functions, then select an item
for connections or a hash-checked source excerpt. **Mermaid code** opens the
diagram text. Edit it and choose **Render draft**, import a local `.mmd`, or
export Mermaid text and SVG. Drafts are clearly marked as sketches: editing a
diagram changes neither source files nor the saved source analysis. They survive
close/reopen inside the running app; export them before quitting for durable
retention. A missing source snapshot does not prevent local Mermaid authoring.

Opening the tool reads the saved snapshot without another analysis. Choose
**Refresh analysis** explicitly to create or update it. SOURCE CHANGED and PARTIAL
remain visible; a drawing does not prove that its arrows execute. Views are
bounded to 34 source items and 48 grouped connections; drill down or filter to
inspect smaller parts. This extends the copied GitDiagram viewer with local
Source Lens evidence and authoring, rather than including GitDiagram's remote
generation service.

Local drafts accept up to 24,000 characters. External resources, URLs, image
syntax, front matter and node metadata (`@{…}`) are refused before rendering;
embedded initialization directives are removed and SVG is sanitized. Standard
flowcharts, sequence diagrams and other local Mermaid syntax use the pinned
renderer. A rendering error stays inside Source Map.

## Preserved source explorer

Choose **Open source explorer** for the original graph/list/inspector workbench.
The existing **Project Map → OPEN FLOW MAP** action also opens it directly.
Choose **Analyse source** there to create a snapshot when none exists, or
**Refresh analysis** after source changes. Opening a cached map never starts
another analysis.

Choose **Diagram view** in the graph panel for another view of the current
bounded source snapshot. It reuses the pinned GitDiagram MIT viewer over local
Source Lens data; it does not analyse source again or contact GitHub, model
providers, or other remote services. This view draws at most 34 nodes and 48
links at a time. The existing graph, source list, filters, and hash-checked
inspector remain available, and **Source graph** returns to them.

This is one shared developer viewer inside AnisGuard. It can inspect an explicitly
selected eligible project without installing a separate app in that repository.
The six connected projects have already been analysed through this shared viewer;
their own source, settings and memory were not changed. Source Lens itself remains
available as the optional command-line tool in `tools/source-lens/`.

Start with the module overview. Open a module, a file, then a class or function
to see smaller connections. Select a node or relation to inspect its source
location and evidence. Use the source/target navigation to follow a connection
into another file. Search, relation filters, direction and trace controls help
isolate a question. The keyboard list provides the same selection and drilldown
without relying on the canvas. JSON preserves the graph evidence; PNG exports
the current visible diagram.

Ordinary wheel gestures scroll the map window and its panels. Hold Ctrl/Cmd while
using the wheel to zoom the graph, or unlock **Toggle wheel zoom** beside the
zoom/fit controls. Close, Back and breadcrumbs stay at the top while scrolling.
Use arrow keys, Page Up/Down and Home/End on the focused window, list or inspector.
Closing the map returns to the same position in the main app.

For a large project, enter a relative folder or source file in **Source scope**
and analyse that selection. `.` means the project source overview. Files beyond
the parse budget remain labelled as unparsed inventory where inventory bounds
allow. They carry no invented symbols or source evidence. Analyse that file or
folder to inspect it. A focused map resolves relationships only within its
selected source set; an external target can therefore remain unresolved.

## What the arrows establish

| Link | Meaning | Limit |
| --- | --- | --- |
| Imports | A local source import/include was resolved | Conditional and dynamic loading can remain unknown |
| Calls | A statically identifiable call has a source declaration target | Runtime dispatch, aliases, macros and overloads are incomplete |
| HTTP | A literal browser request matches a statically identified Python route and handler | Matching source does not prove that the request was executed or accepted |
| References | Other source-backed references where supplied | Read the individual evidence before interpreting them |

Every relation has source path, line range and SHA256 evidence. The map describes
static source structure. It does not establish live client connectivity, actual
execution order, complete control flow, model behavior or performance bottlenecks.
Unresolved facts and omitted coverage remain visible. An absence of arrows is
not proof that code is unused.

AnisGuard's own module headings are reviewed presentation groups over its source
files. Other repositories use their own directories rather than inheriting
AnisGuard's architecture names, settings or memory.

## Local operation and scope

The optional Source Lens tool supports JavaScript, TypeScript, Python, C++ and
Rust source evidence. The graph profile uses TypeScript AST and Tree-sitter
parsers. The existing bounded analyser and full REA engine remain separate
commands with their original profiles. The automatic map does not run Ghidra,
target code, package scripts, models or workers.

C, PowerShell, Bash, HTML, CSS, C# and other unsupported extensions are counted
in coverage but are not parsed into this automatic source graph. Full REA's
separate binary/native workflows do not make those source formats supported.

Analysis reads the explicitly selected canonical project root. Hidden/private
directories, memories, credentials, dependencies, vendored code, build products,
recovery archives and symlinks are excluded. Tests/tools/drafts are omitted from
the default application view and can be selected explicitly when eligible.
Supported source files named `memory_lifecycle.py` remain ordinary application
source; private memory data remains excluded.

Generated graph caches stay under the AnisGuard application's
`.codex/cache/project-flow/`, keyed by exact repository and source selection.
Nothing is deployed to another project. Refresh replaces generated cache data
only; it never changes project code, configuration or memory. Source excerpts
require a hash in that selection's analysed manifest. Changed files produce a
conflict instead of showing old evidence as current. Source and directory
freshness checks are observations, not an atomic snapshot of a concurrently
changing repository.

The default graph profile parses at most 1,024 source files, inventories at most
4,096 source paths, visits at most 40,000 directory entries and reads at most
32 MiB total, with a 512 KiB per-file bound. Per-file facts and analysis time are
also bounded. The response reports actual coverage and omissions. Each canvas
view displays at most 180 nodes and 600 links; drilldown, filtering and focused
source selection reveal smaller parts without drawing the entire graph at once.

## Installation and platform boundary

The Python backend and a supported Node.js installation are required. In a source
checkout or a runtime candidate containing the optional tool, install its exact
lock and build it:

```sh
cd tools/source-lens
npm ci --ignore-scripts --no-audit --no-fund
npm run build
```

Source Lens requires Node.js `^22.19.0 || >=24.11.0`. Dependencies are pinned in
its lock. Public runtime candidates exclude installed dependencies, native
Ghidra/JDK trees, caches and private provenance receipts. Their absence must be
resolved by the optional installation recipe before source analysis works.
The complete local REA engine has its own pinned setup and notices documented
in [the Source Lens guide](../tools/source-lens/README.md).

This implementation qualifies safe source access on Linux. The PowerShell
fallback explicitly returns unavailable. Windows source access, Windows/family
acceptance and fresh package installation remain separate gates.

## HTTP and command entry points

All paths are relative to the local AnisGuard backend:

- `GET /api/project-flow?dir=<canonical-root>&selection=.` inspects a cache only.
- `POST /api/project-flow/analyze` accepts JSON `dir` and optional `selection`,
  using the existing `X-AnisGuard-Token` control.
- `GET /api/project-flow/source` accepts `dir`, `selection`, `path`, `sha256`
  and optional `line`, returning a bounded matching excerpt.

Local repository maps run entirely offline. The optional **Public GitHub
Repository** flow sends only the chosen `owner/repo` name and file-list/file
requests to `api.github.com` (or performs a reviewed shallow sandbox clone when
you confirm it).

Before running the portable graph command from a fresh source checkout, build
the TypeScript AST parser once:

```sh
cd tools/source-lens && npm ci --ignore-scripts && npm run build && cd ../..
node tools/source-lens/dist/graph-cli.js --workspace /exact/project --path src
```

Renderer and reuse decisions are documented in
[the dated tool comparison](research/PROJECT_FLOW_TOOLS_2026-10-18.md).


The source graph combines Cytoscape with copied MIT xyflow control/DevTools
styles and SVG icons. Exact copied files and source pin are recorded in
[the xyflow provenance](../ui/vendor/xyflow/PROVENANCE.json). The optional
diagram view adapts GitDiagram's pinned MIT viewer and viewport; exact origin,
changes, and its local-only boundary are in
[its provenance](../ui/vendor/gitdiagram/PROVENANCE.json). GitDiagram's cloud
generation service is not included. Larger and denser maps can still require
zoom, search, or a smaller source scope. These checks do not establish owner
visual acceptance or acceptance of the separate live liaison station.
