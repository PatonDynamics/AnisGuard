# Third-Party Notices

AnisGuard's original source code is licensed under the Apache License, Version 2.0 ([`LICENSE`](LICENSE)). Third-party libraries, vendored frontend bundles, fonts, static analysis components, and adapted communication prose retain their own copyrights, licenses, and notice files as recorded below. Project and product names identify provenance or compatibility only and do not imply endorsement.

---

## 1. Vendored & Adapted Frontend Assets (`ui/vendor/`, `ui/fonts/`)

| Component | Upstream Source & Pin | License & Copyright | Local Scope & Notice Files |
| --- | --- | --- | --- |
| **Cytoscape.js** (`3.34.4`) | [`cytoscape/cytoscape.js`](https://github.com/cytoscape/cytoscape.js) (`e394aa858b0699a67be8f9ab426823ae1aae7813`) | **MIT** — `Copyright (c) 2016-2026, The Cytoscape Consortium` | Unmodified browser bundle [`ui/vendor/cytoscape/cytoscape.min.js`](ui/vendor/cytoscape/cytoscape.min.js); license at [`ui/vendor/cytoscape/LICENSE`](ui/vendor/cytoscape/LICENSE); hashes at [`ui/vendor/cytoscape/PROVENANCE.json`](ui/vendor/cytoscape/PROVENANCE.json). |
| **GitDiagram** (MCP viewer & helpers) | [`ahmedkhaleel2004/gitdiagram`](https://github.com/ahmedkhaleel2004/gitdiagram) (`310e2e696b1953cec0e76560cad5e9cd7ca5d964`) | **MIT** — `Copyright (c) 2024 Ahmed Khaleel` | Copied helpers (`viewport.ts` with readable-mode viewport adjustment, `mermaid-diagram-helpers.ts`, `mermaid-security.ts`, `mermaid-config.ts`) and adapted viewer [`ui/source-map-viewer.js`](ui/source-map-viewer.js) / [`ui/source-map-viewer.css`](ui/source-map-viewer.css) bundled into `ui/vendor/gitdiagram/source-map-viewer.js`. License at [`ui/vendor/gitdiagram/LICENSE`](ui/vendor/gitdiagram/LICENSE); provenance at [`ui/vendor/gitdiagram/PROVENANCE.json`](ui/vendor/gitdiagram/PROVENANCE.json). |
| **GitDiagram Bundle Sidecar (`mermaid`, `dompurify`, `lodash-es`, `cytoscape.esm`, `regenerator-runtime`)** | Built via `esbuild` from `package.json` (`mermaid@12.1.0`, `dompurify@3.4.17`) | **MIT** (`mermaid`, `lodash-es` / `OpenJS Foundation`, `Promises/A+ 1.1.1 Thenable` / Ralf S. Engelschall, jQuery event model, Bezier curve generator / Gaetan Renaudeau, Runge-Kutta spring physics / Koen Bok, `regenerator-runtime`); **Apache-2.0 OR MPL-2.0** (`dompurify@3.4.17`, `(c) Cure53 and other contributors`) | Complete generated bundle legal sidecar preserved at [`ui/vendor/gitdiagram/source-map-viewer.js.LEGAL.txt`](ui/vendor/gitdiagram/source-map-viewer.js.LEGAL.txt) (verified by `npm run check:source-map-viewer`). |
| **xyflow / React Flow UI Primitives** | [`xyflow/xyflow`](https://github.com/xyflow/xyflow) (`654ba5a5e04f3404bc4db2eee88bfa15866d203d`) | **MIT** — `Copyright (c) 2019-2025 webkid GmbH` | Verbatim stylesheets (`init.css`, `style.css`, `devtools.css`) and native DOM SVG ports of Controls icons (`Plus`, `Minus`, `FitView`, `Lock`, `Unlock`) and DevTools layout patterns. License at [`ui/vendor/xyflow/LICENSE`](ui/vendor/xyflow/LICENSE); provenance at [`ui/vendor/xyflow/PROVENANCE.json`](ui/vendor/xyflow/PROVENANCE.json). |
| **Decomp-Anything** | [`giveen/decomp.anything`](https://github.com/giveen/decomp.anything) (`208df855e44008bdb876c0169149cd2ea2e9a49e`) | **MIT** — `Copyright (c) 2026 Sam Wolfs` | Adapted Source Lens console HTML structure ([`ui/source-lens-console.html`](ui/source-lens-console.html)), CSS (`ui/vendor/decomp-anything/console-components.css`), and C tokenizer (`ui/vendor/decomp-anything/highlight.js`). License at [`ui/vendor/decomp-anything/LICENSE.txt`](ui/vendor/decomp-anything/LICENSE.txt); provenance at [`ui/vendor/decomp-anything/PROVENANCE.json`](ui/vendor/decomp-anything/PROVENANCE.json). |
| **Inter Font** | [`rsms/inter`](https://github.com/rsms/inter) | **SIL Open Font License 1.1** — `Copyright 2020 The Inter Project Authors` | Bundled webfont `ui/fonts/inter-latin.woff2`; full OFL text at [`ui/fonts/Inter-OFL.txt`](ui/fonts/Inter-OFL.txt). |
| **JetBrains Mono Font** | [`JetBrains/JetBrainsMono`](https://github.com/JetBrains/JetBrainsMono) | **SIL Open Font License 1.1** — `Copyright 2020 The JetBrains Mono Project Authors` | Bundled webfonts `ui/fonts/jetbrains-mono-latin.woff2` and `jetbrains-mono-italic-latin.woff2`; full OFL text at [`ui/fonts/JetBrains-Mono-OFL.txt`](ui/fonts/JetBrains-Mono-OFL.txt). |
| **Orbitron Font** | [`theleagueof/orbitron`](https://github.com/theleagueof/orbitron) | **SIL Open Font License 1.1** (Reserved Font Name: `"Orbitron"`) — `Copyright 2018 The Orbitron Project Authors` | Bundled webfont `ui/fonts/orbitron-latin.woff2`; full OFL text at [`ui/fonts/Orbitron-OFL.txt`](ui/fonts/Orbitron-OFL.txt). |

---

## 2. Source Lens (`tools/source-lens/`, `@local/source-lens` `0.3.0`) & REA Static Extractor

Source Lens bundles a hash-bound static application-source extractor closure from REA alongside pinned TypeScript, Babel, and Tree-sitter WASM dependencies. See [`tools/source-lens/THIRD_PARTY_NOTICES.md`](tools/source-lens/THIRD_PARTY_NOTICES.md), [`tools/source-lens/UPSTREAM_PROVENANCE.json`](tools/source-lens/UPSTREAM_PROVENANCE.json), and [`tools/source-lens/LOCAL_PORT_PROVENANCE.json`](tools/source-lens/LOCAL_PORT_PROVENANCE.json).

| Component | Version / Commit | License & Copyright | Notes |
| --- | --- | --- | --- |
| **REA static application-source extractor (`src/vendor/rea/`)** | [`morluto/rea`](https://github.com/morluto/rea) (`e55ef7213515ba204c3d88a4487b4ee6a2773b06`) | **MIT** — `Copyright (c) 2026 morluto` | 73 hash-bound files preserved unchanged; notice at [`tools/source-lens/licenses/REA-MIT.txt`](tools/source-lens/licenses/REA-MIT.txt). |
| **Optional full REA engine (`engines/rea/`)** | `rea-agents` `7.1.0` | **MIT** (REA) + external engine notices | Separately installed optional engine; full dependency and external tool notices preserved in [`tools/source-lens/engines/rea/licenses/REA-THIRD-PARTY-NOTICES.md`](tools/source-lens/engines/rea/licenses/REA-THIRD-PARTY-NOTICES.md). |
| **`@vscode/tree-sitter-wasm`** | `0.3.1` | **MIT** — `Copyright (c) Microsoft Corporation` | Runtime + C++/Rust/Python WASM grammars (`tools/source-lens/licenses/Microsoft-tree-sitter-wasm-MIT.txt`, `tree-sitter-*.txt`). |
| **`tree-sitter-wasm`** | `2.0.4` | **MIT** (plus per-grammar **MIT / Apache-2.0 / MPL-2.0**) | 59 license-verified ABI-15 Tree-sitter WASM grammars; grammars without explicit license files (e.g., `tree-sitter-clojure`) are excluded and handled by the local structural lexer. |
| **`@babel/parser`, `@babel/types`, `@babel/helper-string-parser`, `@babel/helper-validator-identifier`** | `8.0.4` / `8.0.6` | **MIT** | Notices in `tools/source-lens/licenses/Babel-*.txt`. |
| **`zod`** | `4.4.3` | **MIT** — `Copyright (c) 2025 Colin McDonnell` | Notice at [`tools/source-lens/licenses/Zod-MIT.txt`](tools/source-lens/licenses/Zod-MIT.txt). |
| **`canonicalize`** | `3.0.0` | **Apache-2.0** | Notice at [`tools/source-lens/licenses/Canonicalize-Apache-2.0.txt`](tools/source-lens/licenses/Canonicalize-Apache-2.0.txt). |
| **`typescript`** | `6.0.3` | **Apache-2.0** | License and third-party notices at [`tools/source-lens/licenses/TypeScript-Apache-2.0.txt`](tools/source-lens/licenses/TypeScript-Apache-2.0.txt) and [`tools/source-lens/licenses/TypeScript-ThirdPartyNoticeText.txt`](tools/source-lens/licenses/TypeScript-ThirdPartyNoticeText.txt). |
| **`@types/node`** (devDependency) | `22.20.2` | **MIT** | Type definitions declared in `tools/source-lens/package.json`. |

---

## 3. Adapted Communication Guidance (Markdown Prose Only)

Two documentation/skill prose files—[`docs/ATTENTION_KIND_STYLE.md`](docs/ATTENTION_KIND_STYLE.md) and [`.agents/skills/clear-context/SKILL.md`](.agents/skills/clear-context/SKILL.md)—adapt phrasing from two upstream Markdown guides. No upstream executable code, installer, hook, or binary is adopted, and the separately authored finite-context doctrine ([`.agents/skills/clear-context/references/finite-context.md`](.agents/skills/clear-context/references/finite-context.md)) and AnisGuard source code remain independent. Both complete upstream license texts are preserved in [`.agents/skills/clear-context/references/UPSTREAM_LICENSE.txt`](.agents/skills/clear-context/references/UPSTREAM_LICENSE.txt).

1. **`ayghri/i-have-adhd`** (Ayoub Ghriss, commit [`723af7d9afaf43eb871dbcce6129e2bf80de90d5`](https://github.com/ayghri/i-have-adhd/blob/723af7d9afaf43eb871dbcce6129e2bf80de90d5/skills/i-have-adhd/SKILL.md)) — **MIT** (`Copyright (c) 2026 Ayoub Ghriss`). Adapted wording: direct actions, bounded steps, progress updates, matter-of-fact errors.
2. **`alexgreensh/attention-span`** (`output-styles/attention-kind.md`, Alex Greenshpun, verified reference revision [`39c6b46b24dddecc4cef4e3ab8dc36d3fbffeb42`](https://github.com/alexgreensh/attention-span/blob/39c6b46b24dddecc4cef4e3ab8dc36d3fbffeb42/output-styles/attention-kind.md)) — **GNU Affero General Public License v3.0 (AGPL-3.0)**. Adapted wording: answer-first phrasing, retention of decisive facts, skimming anchors, arrow sequences, and plain language. Attention-span-derived wording retains its separate **AGPL-3.0** notice and is explicitly **not** represented as MIT material.

---

## 4. Declared Root Node & Python Dependencies

These dependencies are declared in [`package.json`](package.json), [`package-lock.json`](package-lock.json), [`requirements.txt`](requirements.txt), and [`requirements-dev.txt`](requirements-dev.txt) rather than tracked as vendored source trees:

### Root npm Dependencies (`package.json` / `package-lock.json`)
- **Runtime (bundled into `ui/vendor/gitdiagram/source-map-viewer.js`):** `dompurify` `3.4.17` (`MPL-2.0 OR Apache-2.0`), `mermaid` `12.1.0` (`MIT`).
- **Development & Build:** `esbuild` `0.28.2` (`MIT`), `@playwright/test` `^1.62.0` (`Apache-2.0`), `eslint` `^10.8.0` (`MIT`), `@eslint/js` `^10.0.1` (`MIT`), `prettier` `^3.9.6` (`MIT`), plus lockfile transitive packages across `MIT`, `Apache-2.0`, `ISC`, `BSD-2-Clause`, `BSD-3-Clause`, `MPL-2.0 OR Apache-2.0`, `EPL-2.0`, `BlueOak-1.0.0`, and `Unlicense`.

### Python Dependencies (`requirements.txt` & `requirements-dev.txt`)
- **Runtime (`requirements.txt`):** `pywebview` `6.2.1` (`BSD-3-Clause`), `pycairo` `1.25.1` (Linux only, `LGPL-2.1-only OR MPL-1.1`), `pythonnet` `3.1.0` (Windows only; governed by its upstream MIT license when installed on Windows), `pyinstaller` `6.21.0` (`GPL-2.0-or-later` with PyInstaller bootloader exception allowing non-free/other-licensed application bundles), `mcp` `1.30.0` (`MIT`), `requests` `2.34.2` (`Apache-2.0`), `urllib3` `2.8.0` declared (`MIT`).
- **Development (`requirements-dev.txt`):** `pytest` `9.1.1` (`MIT`), `pytest-asyncio` `1.4.0` (`Apache-2.0`), `pytest-cov` `7.1.0` (`MIT`), `ruff` `0.15.22` (`MIT`), `mypy` `2.3.1` (`MIT`), `pip-audit` `2.10.1` (`Apache-2.0`).

---

## 5. Research & Benchmark Attribution

Design inspirations and external benchmark specifications—including MemPoison (`arXiv:2607.14651`, CC BY 4.0 attribution rules), Discovery Loop (`ucsandman/discovery-loop`, MIT methodology review without copied source), ANIS (`arXiv:2606.28270`), HeLa-Mem (`arXiv:2604.16839`), DeCoR (`arXiv:2603.21024`), GDP-RAG (`arXiv:2606.22681`), LongMemEval (`arXiv:2410.10813`), HippoRAG (`arXiv:2405.14831`), FlyHash / Fly-LSH (Dasgupta et al., *Science* 2017), PDGD (Oosterhuis & de Rijke, *CIKM* 2018), Zoekt BM25F, and Aider repomap—are documented separately in [`docs/RESEARCH_ATTRIBUTION.md`](docs/RESEARCH_ATTRIBUTION.md). Retrieval or use of external arXiv metadata/papers remains subject to [arXiv API Terms of Use](https://info.arxiv.org/help/api/index.html) and each paper's individual license.
