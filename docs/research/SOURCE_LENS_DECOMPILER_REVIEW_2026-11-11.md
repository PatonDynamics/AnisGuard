# SourceLens decompiler and reuse workbench review — 11 November 2026

**Recommendation: make decompilation and reviewed module reuse the main SourceLens workflow, beginning with the existing REA/Ghidra path and
a contained adaptation of decomp.anything's finished RE console. Preserve source maps and source/relationship browsing as supporting
capabilities.**

This is current primary-source research and an implementation proposal. No tool was installed, target binary executed, external executable
downloaded, third-party code adopted, or provider registration changed during this review. Documentation and source text were read over
HTTPS; repository metadata and licence files were checked at the revisions below. Upstream feature and performance descriptions are claims
to test locally, not measured AnisGuard results.

## Intended owner outcome

Open an authorised software artifact, identify its components, recover readable code through the appropriate existing engine, follow
functions and references, and select a useful component for a licence-aware adaptation into a named destination project. Keep the original
artifact and every recovered/generated representation distinguishable. Show what was recovered, inferred, unresolved, and verified.

The useful main path is **open target → inspect functions → read decompiled code → trace relevant behaviour → select a component → review
reuse conditions → adapt and verify**. A diagram alone does not deliver that path. Whole-application reconstruction and byte-matching
recompilation are separate, harder outcomes; a decompiler's readable pseudocode does not establish either.

## Existing SourceLens context and protected capabilities

- Local `tools/source-lens/THIRD_PARTY_NOTICES.md` identifies a selective, unchanged 73-file REA source extractor at `e55ef7213515ba204c3d88a4487b4ee6a2773b06`, under MIT; `UPSTREAM_PROVENANCE.json` identifies upstream as `morluto/rea`. This is not the complete REA application or all its optional engines.
- The conductor identifies existing SourceLens REA/Ghidra integration as the starting implementation path. This research did not run it, establish the installed versions, or qualify its current UI and native output. Those are first-step implementation checks.
- Preserve the existing source map capability, its provenance, and source/relationship navigation. Keep the standalone SourceLens change separate from Project Map ownership and stored project data.
- Keep raw input, extracted files, source-map recovery, engine pseudocode, and agent-written adaptations separate, with links between their identities. Do not overwrite an input with a recovered approximation.

## What the different tools actually do

**Source analysis** reads available source and identifies structure. **Unbundling** splits a production JavaScript bundle into modules;
**deobfuscation** simplifies deliberately confusing code. **Disassembly** shows processor instructions. **Decompilation** reconstructs a
higher-level approximation from compiled instructions or bytecode. **Matching decompilation** repeatedly compiles reconstructed source and
compares it with the original machine code. These are complementary operations with different evidence and failure limits.

Source maps can sometimes provide original source and names for a JavaScript artifact. They should be checked before inventing names or
interpreting transformed output as original source. Native C-like output is usually pseudocode: names, types, source organisation and some
semantics may be missing or inferred.

## Current shortlist

Revision dates below are the observed default-branch commit dates in UTC, not promises of release quality or future maintenance. All listed
repositories were unarchived when checked. Each licence is for the tool's own covered code; dependencies, assets, plugins and analysed
targets need their own checks. The immutable links make this snapshot reproducible even when a default branch changes.

| Tool | Actual role and practical SourceLens fit | Reviewed revision / licence | Maintenance signal and decision |
| --- | --- | --- | --- |
| [REA](https://github.com/morluto/rea/blob/a8e815d664340f92635c9eda57639ed460e06f1d/README.md) | Local orchestration across native binaries, JavaScript/Electron, managed code and other artifacts; CLI and MCP. Native decompilation is supplied by a selected engine. | `a8e815d664340f92635c9eda57639ed460e06f1d`; [MIT](https://github.com/morluto/rea/blob/a8e815d664340f92635c9eda57639ed460e06f1d/LICENSE). | Commit 10 Nov; [6.8.0 release](https://github.com/morluto/rea/releases/tag/rea-agents-6.8.0), 25 Oct. Prefer extending the existing integration before adding overlapping orchestration. |
| [Ghidra](https://github.com/NationalSecurityAgency/ghidra/tree/42db038f3c88c6bd7e9bedbb919138111f8b77fd) | Broad native disassembly, decompilation, references and analysis; established desktop workbench and headless/scriptable analysis. | `42db038f3c88c6bd7e9bedbb919138111f8b77fd`; [Apache-2.0](https://github.com/NationalSecurityAgency/ghidra/blob/42db038f3c88c6bd7e9bedbb919138111f8b77fd/LICENSE), with third-party notices. | Commit 10 Nov. First native baseline through the existing SourceLens path; measure cold import and targeted follow-up separately. |
| [Kuna](https://github.com/Noelo-Lab/kuna/blob/9ce03fa874c298db4dc284da1bed54c6b7348d8f/README.md) | Rust native decompiler derived from Ghidra; standalone CLI, browser WASM and Ghidra integration. CLI project export includes C, headers and assembly. | `9ce03fa874c298db4dc284da1bed54c6b7348d8f`; [Apache-2.0](https://github.com/Noelo-Lab/kuna/blob/9ce03fa874c298db4dc284da1bed54c6b7348d8f/LICENSE) plus [NOTICE](https://github.com/Noelo-Lab/kuna/blob/9ce03fa874c298db4dc284da1bed54c6b7348d8f/NOTICE). | Commit 9 Nov; [v1.995](https://github.com/Noelo-Lab/kuna/releases/tag/v1.995), 10 Nov. Strong optional speed/quality comparison candidate; experimental claims require fixtures and memory limits. |
| [radare2](https://github.com/radareorg/radare2/blob/2a1b07d472ea18dc0bdde6b4f5a8a3ac0f67b725/README.md) | Native inspection, disassembly and scripting through CLI/r2pipe; decompiler choice is a separate plugin/engine concern. | `2a1b07d472ea18dc0bdde6b4f5a8a3ac0f67b725`; [mostly LGPLv3, mixed plugins/dependencies](https://github.com/radareorg/radare2/blob/2a1b07d472ea18dc0bdde6b4f5a8a3ac0f67b725/COPYING.md). | Commit 10 Nov. Useful targeted inspection alternative; do not call its entire output original C or assume every shipped plugin shares one licence. |
| [Rizin](https://github.com/rizinorg/rizin/tree/4162458dc4fc61c6e78c90fd80cbc31e03641444) / [Cutter](https://github.com/rizinorg/cutter/tree/e1f94ecc55022fc3751df2f6f3413c02cc41824d) | Rizin supplies scriptable binary analysis; Cutter supplies an existing desktop reverse-engineering UI with plugin support. | Rizin `4162458dc4fc61c6e78c90fd80cbc31e03641444`, [LGPLv3](https://github.com/rizinorg/rizin/blob/4162458dc4fc61c6e78c90fd80cbc31e03641444/COPYING.LESSER) and component licences; Cutter `e1f94ecc55022fc3751df2f6f3413c02cc41824d`, [GPLv3](https://github.com/rizinorg/cutter/blob/e1f94ecc55022fc3751df2f6f3413c02cc41824d/COPYING). | Commits 10 Nov / 3 Nov. Good existing tool UI; Qt/C++ desktop structure and copyleft need an explicit integration decision before copying into a web UI. |
| [RetDec](https://github.com/avast/retdec/blob/9450585772e6f1c18e5f0b2ad5518a18d6bce71e/README.md) | LLVM-based native machine-code decompiler with a CLI and multiple formats/architectures. | `9450585772e6f1c18e5f0b2ad5518a18d6bce71e`; [MIT](https://github.com/avast/retdec/blob/9450585772e6f1c18e5f0b2ad5518a18d6bce71e/LICENSE), separate third-party notices. | Commit 26 May; upstream explicitly reports limited maintenance. Keep as a comparison option, below the current Ghidra/Kuna path. |
| [ILSpy](https://github.com/icsharpcode/ILSpy/blob/31986eb5d0ae5b3b64ec294ba19640dcf44f139c/README.md) | Actual .NET assembly decompiler; reusable engine, ILSpyCmd and current cross-platform Avalonia desktop UI. | `31986eb5d0ae5b3b64ec294ba19640dcf44f139c`; [MIT](https://github.com/icsharpcode/ILSpy/blob/31986eb5d0ae5b3b64ec294ba19640dcf44f139c/LICENSE), separate third-party notices. | Commit 10 Nov. Preferred managed .NET engine candidate when a real DLL/EXE requirement appears; do not route arbitrary native EXEs to it. |
| [JADX](https://github.com/skylot/jadx/blob/0b8aabad82346a90a9984155eb8044832734e7d7/README.md) | DEX/APK to Java-like code, resource decoding, GUI and CLI. | `0b8aabad82346a90a9984155eb8044832734e7d7`; [Apache-2.0](https://github.com/skylot/jadx/blob/0b8aabad82346a90a9984155eb8044832734e7d7/LICENSE). | Commit 7 Nov. Established Android baseline; surface per-method decompilation failures instead of promising complete source recovery. |
| [ASC](https://github.com/MG1937/ASC/tree/7f25520ee8b3ff9b089d881b1e2d01480910e97b) / [rust_ASC](https://github.com/MG1937/rust_ASC/tree/0daddfb832b24bd0e43e76a9365eab4673db0cec) | Agent-oriented Android inspection and class decompilation; Rust version exposes CLI/MCP and full APK pseudocode export through radguard. | ASC `7f25520ee8b3ff9b089d881b1e2d01480910e97b`, [Apache-2.0](https://github.com/MG1937/ASC/blob/7f25520ee8b3ff9b089d881b1e2d01480910e97b/LICENSE); Rust `0daddfb832b24bd0e43e76a9365eab4673db0cec`, [Apache-2.0](https://github.com/MG1937/rust_ASC/blob/0daddfb832b24bd0e43e76a9365eab4673db0cec/LICENSE). | Commits 30 Oct / 28 Oct; Rust release [v0.1.2-post1](https://github.com/MG1937/rust_ASC/releases/tag/v0.1.2-post1), 28 Oct. Promising on-demand path for older hardware; benchmark and radguard dependency review remain necessary. |
| [Vineflower](https://github.com/Vineflower/vineflower/blob/b8273988af850e8cfb234ca08d129058502b032f/README.md) | JVM class/JAR decompiler; console and library integration, modern Java syntax support. | `b8273988af850e8cfb234ca08d129058502b032f`; [Apache-2.0](https://github.com/Vineflower/vineflower/blob/b8273988af850e8cfb234ca08d129058502b032f/LICENSE.md). | Default-branch commit 29 Apr; repository push activity 3 Nov is not proof that its main code changed then. Use for JVM targets rather than conflating class files with Android DEX. |
| [Wakaru](https://github.com/pionxzh/wakaru/blob/0e4e3fd671b88cb565e5434b872ac6780f7b1074/README.md) | JavaScript unbundling and syntax recovery; CLI, standalone binaries and browser playground. Source-map recovery is part of its documented workflow. | `0e4e3fd671b88cb565e5434b872ac6780f7b1074`; [Apache-2.0](https://github.com/pionxzh/wakaru/blob/0e4e3fd671b88cb565e5434b872ac6780f7b1074/LICENSE). | Commit 8 Nov. Strong complementary Electron/frontend lane; rewritten syntax and inferred names are not guaranteed original source. |
| [webcrack](https://github.com/j4k0xb/webcrack/blob/c80eec5f00622b86cea871d68349750ce950201f/README.md) | JavaScript deobfuscation, unminification and webpack/Browserify unpacking; CLI/API/playground. | `c80eec5f00622b86cea871d68349750ce950201f`; [MIT](https://github.com/j4k0xb/webcrack/blob/c80eec5f00622b86cea871d68349750ce950201f/LICENSE). | Commit 26 Jul. Optional preprocessing for supported patterns; isolated-vm and sandbox behaviour need review before handling untrusted input. |
| [GhidraMCP](https://github.com/LaurieWired/GhidraMCP/tree/1e980252087b2479a21b9ca6d82d5829538651a7) / [GhydraMCP](https://github.com/TeskesLab/GhydraMCP/tree/ca2779a3eaf462a13b67c187703c2d263f0292b4) | Bridges to Ghidra; the latter adds multi-instance REST/CLI, headless work and optional Kuna/debugger integration. They are not independent decompiler engines. | `1e980252087b2479a21b9ca6d82d5829538651a7`, [Apache-2.0](https://github.com/LaurieWired/GhidraMCP/blob/1e980252087b2479a21b9ca6d82d5829538651a7/LICENSE); `ca2779a3eaf462a13b67c187703c2d263f0292b4`, [Apache-2.0](https://github.com/TeskesLab/GhydraMCP/blob/ca2779a3eaf462a13b67c187703c2d263f0292b4/LICENSE). | Commits 10 Oct / 8 Nov. Avoid a redundant second bridge unless a measured feature gap warrants it; GhydraMCP recommends its CLI over its legacy MCP bridge. |
| [decomp.anything](https://github.com/giveen/decomp.anything/blob/208df855e44008bdb876c0169149cd2ea2e9a49e/README.md) | Existing matching-decompilation workbench plus a graphical REA console: functions, pseudocode, strings, call/flow graphs and generated tool forms. | `208df855e44008bdb876c0169149cd2ea2e9a49e`; [MIT](https://github.com/giveen/decomp.anything/blob/208df855e44008bdb876c0169149cd2ea2e9a49e/LICENSE). | Created 19 Oct; commit 10 Nov. **Preferred contained UI donor for review and pilot.** No published latest release was returned by GitHub; do not confuse current source with a qualified release. |
| [decompdecomp](https://github.com/n-delic/decompdecomp/blob/18ff563b9d8b8629de70f184a16f192c1c8d760e/README.md) | Desktop agent workbench for game matching decompilation, original toolchains, function maps and rebuildable exports. | `18ff563b9d8b8629de70f184a16f192c1c8d760e`; [AGPLv3](https://github.com/n-delic/decompdecomp/blob/18ff563b9d8b8629de70f184a16f192c1c8d760e/LICENSE), with separate MIT notice for inherited decomp.wtf code. | Created 15 Oct; commit 9 Nov; [v1.0.9-alpha.5](https://github.com/n-delic/decompdecomp/releases/tag/v1.0.9-alpha.5), 6 Nov. Strong workflow reference; current licence differs from older MIT snippets/forks. |

The review does not rank tools by stars. Recent commits establish activity, not correctness, safety, output quality or suitability for this
machine. Kuna and rust_ASC speed figures in their READMEs remain upstream benchmark claims; hardware, artifacts, scope and worker counts
matter.

## The half-remembered new tool: candidates, not identification

- **Kuna** is plausible if the remembered news concerned a new fast Rust native decompiler or one that AI agents improve. It was created 7 June 2026 and had a release on 10 November. Its browser interface also makes it relevant to SourceLens.
- **rust_ASC / Droid ASC** is plausible if the news concerned very fast Android decompilation or low-memory queries. rust_ASC was created 16 October; its Python reference project is older. Its format scope is Android, not arbitrary desktop binaries.
- **decompdecomp / decomp.anything / decomp.wtf** is plausible if the remembered item showed agents working through a game/function map and compiling until machine code matched. The two continuing repositories were created in mid-October; their names and licences are different.
- **[DecompileAnything](https://github.com/DrBellubins/DecompileAnything/tree/9aa9243a7ce76899188f5fabb91262e66408cfbc)** is a particularly recent name match: created 3 November, commit 10 November. Its README describes an x86 C/C++ compile-and-diff loop with Ghidra and original toolchain requirements. No root licence file or GitHub-recognised licence was found at this pin. Treat its code/UI as unavailable for adoption until an actual applicable grant is established; a public repository alone supplies no reuse permission.

No evidence identifies which one the owner saw. These descriptions provide recognition clues without making the research depend on
recovering that identity.

## Preferred first integration: reuse the RE console as a coherent feature

**Donor:** `giveen/decomp.anything` at `208df855e44008bdb876c0169149cd2ea2e9a49e`.
The donor's README and source structure support a concrete review candidate, not a completed safety or portability audit. Source inspection
covered the route/controller modules, stylesheet, frontend structure and selected portions of the larger JavaScript/HTML; the complete
dependency and execution review remains a required next step before copying.

| Pinned donor source | Purpose and adaptation boundary |
| --- | --- |
| [`src/decompnet/app/static/console.js`](https://github.com/giveen/decomp.anything/blob/208df855e44008bdb876c0169149cd2ea2e9a49e/src/decompnet/app/static/console.js) | The RE console interaction flow and state: targets, procedures, strings, segments, code/assembly, graph tabs, tool forms and terminal history. It is approximately 59 KB, not a small standalone renderer. |
| [`src/decompnet/app/static/console.css`](https://github.com/giveen/decomp.anything/blob/208df855e44008bdb876c0169149cd2ea2e9a49e/src/decompnet/app/static/console.css) | Scoped cockpit styling and pane/graph/table/terminal layouts. Preserve the useful arrangement and interactions; map colours and surfaces to AnisGuard's theme after reading owner design preferences. |
| [`src/decompnet/app/static/index.html`](https://github.com/giveen/decomp.anything/blob/208df855e44008bdb876c0169149cd2ea2e9a49e/src/decompnet/app/static/index.html) | The surrounding application shell and console DOM. Extracting only the canvas would omit required navigation, controls and result panes. Audit DOM dependencies rather than copying the whole unrelated app. |
| [`src/decompnet/app/console.py`](https://github.com/giveen/decomp.anything/blob/208df855e44008bdb876c0169149cd2ea2e9a49e/src/decompnet/app/console.py) | REA process/catalogue ownership, result shaping, connection identity and call provenance. These behaviours need a compatible AnisGuard boundary, not an unexamined second process manager. |
| [`src/decompnet/app/routes_rea.py`](https://github.com/giveen/decomp.anything/blob/208df855e44008bdb876c0169149cd2ea2e9a49e/src/decompnet/app/routes_rea.py) | Status/settings/catalogue/call/stop/project HTTP routes and background jobs. Adapt to existing server authority, scope and recovery controls. |
| [`src/decompnet/rea.py`](https://github.com/giveen/decomp.anything/blob/208df855e44008bdb876c0169149cd2ea2e9a49e/src/decompnet/rea.py) | REA client/settings/provider discovery dependency, to review with the console before defining copied files. |
| [`tests/console_reconnect.cjs`](https://github.com/giveen/decomp.anything/blob/208df855e44008bdb876c0169149cd2ea2e9a49e/tests/console_reconnect.cjs), [`tests/test_console_reconnect.py`](https://github.com/giveen/decomp.anything/blob/208df855e44008bdb876c0169149cd2ea2e9a49e/tests/test_console_reconnect.py) | Existing reconnect cases to study and adapt where they protect the integrated path; their presence is not evidence they passed locally. |

The first donor review must answer these concrete integration gaps:

1. **Frontend dependencies:** identify shared globals, HTML IDs, assets, routing, theme tokens and project references used by the console. Preserve the complete useful console flow while leaving unrelated team rooms, agent account controls, game compilers, auto-updaters and installers outside the initial copy set.
2. **Authority and target scope:** the donor generates forms for REA's full catalogue, including operations with effects. Its name/annotation-based risk labels are not a sufficient AnisGuard authorization boundary. Expose only the operations the intended first workflow needs and enforce path/operation policy on the backend; reconnects must invalidate stale calls.
3. **Long operations and bounded results:** map asynchronous imports, cancellation, timeouts, truncation and engine errors into existing backend jobs. Preserve provider identity, input hash, addresses, evidence locators and limitations rather than only returning a convenient result object.
4. **Project ownership:** the donor joins functions to its own project database and adjusts addresses to its project model. Replace that dependency with explicit SourceLens artifact identities; test image bases, stripped functions and duplicate names instead of blindly reusing the donor's address assumptions.
5. **Safety and review:** trace input handling, escaping, subprocess arguments, settings, local endpoints and output paths through their full caller/consumer chain. Record exact copied files, modifications, notices and dependency licences in SourceLens provenance before adoption.

Kuna's local browser frontend under
[`integrations/web`](https://github.com/Noelo-Lab/kuna/tree/9ce03fa874c298db4dc284da1bed54c6b7348d8f/integrations/web) is a second concrete
UI reference. It is an attractive later native/WASM option, but introducing another engine and frontend before the existing console path
works would widen the first milestone. Do not replace Ghidra's installed decompiler executable to trial Kuna; use a separately identified
CLI/provider path so provenance and rollback remain clear.

## Recommended architecture and practical workflow

Keep SourceLens as the user-facing workbench and retain its existing Python orchestration and source extractor. Add a coherent decompiler
console over the existing REA/native path. Let each engine perform its specialist work behind a small boundary that reports availability,
accepted artifact kinds, version, operation, target identity, output identity and failure. Start one engine per real format requirement;
avoid a catalogue of buttons with no qualified consumer.

The primary view should make **Decompile**, **Browse functions**, **Trace references**, **Inspect module**, and **Review reuse** directly
reachable. Mapping remains reachable for context and navigation. Do not hide it, replace Project Map, or claim a changed default screen
completes a decompiler feature.

An illustrative Electron workflow is: choose an authorised packaged app → inspect archive and bundled modules → recover embedded source maps
where available → unbundle supported JavaScript → trace the feature across modules and native add-ons → retain raw/recovered representations
→ review a chosen module's licence and dependencies → adapt the permitted implementation into the chosen destination → test its actual entry
point.

For a native library: choose ELF/PE/Mach-O → identify architecture and imported/exported functions → use the existing Ghidra path for one
function → inspect callers and assembly beside pseudocode → record unresolved types/indirect calls → reconstruct a selected behaviour with
explicit tests. A readable function is progress; a working replacement still needs its own validation.

## Licence-aware reuse, separate from inspection

The workbench needs two distinct records: permission to inspect the target and the applicable basis for copying/adapting a selected
component. MIT/Apache licences for REA, Ghidra or the donor console do not license an arbitrary proprietary target. Decompiling something
does not turn its output into open-source code.

For a proposed module reuse, retain the upstream repository and immutable revision, source paths, applicable licence/notice texts,
dependency/asset requirements, intended destination, planned modifications and resulting verification. Mark an unclear or absent licence as
unresolved rather than assigning one. Preserve copied-file notices and distinguish copied implementation from an independently written
implementation based on observed behaviour. This is an engineering provenance workflow, not a legal opinion.

GPL/AGPL candidates are not unusable; they require an explicit compatibility and distribution decision. Keeping a program in a separate
process is an architectural boundary, not automatic proof that all licence obligations disappear. Personal operation, modifying a tool,
distributing it, and serving a modified application over a network are distinct situations.

## Bounded reference trials and acceptance

Before executing or adopting anything new, inspect candidate-owned test/example source, licence and fixture provenance at a fixed revision.
The following trial designs can be prepared and reviewed using source alone; executing a tool remains a later, receipt-bound implementation
step.

| Lane | Safe reference design | Required evidence before qualification |
| --- | --- | --- |
| Existing native path | A small source-owned C fixture with a branch, loop, string, direct call and separate library; create named and stripped variants in a dedicated output directory when the trial is authorised. | Correct input identity, actual Ghidra output, function/address navigation, caller relation, documented approximation, controlled failure and unchanged input. |
| JavaScript/source maps | A tiny source-owned module bundle with and without embedded original sources and one deliberately missing map. | Correct distinction between original recovered source and rewritten approximation; map links preserved; supported unbundling and unsupported cases labelled. |
| Reuse | A small explicitly permitted component from a pinned reference repository, selected only after licence/dependency review. | Destination named; copied and modified paths recorded; notices retained; behaviour exercised through the destination's real entry point. |
| Optional engine comparison | The same bounded fixture through a separately identified Kuna path; later Android/.NET fixtures only for demonstrated needs. | Same input/scope, cold and warm timings, peak memory, errors, output differences and provenance; no quality claim based on elapsed time alone. |

The first implementation milestone should finish the following acceptance set before adding more engines:

- The real SourceLens entry point opens the adapted console and preserves the existing mapping entry points and data.
- An actual authorised native target opens through the current REA/Ghidra path; a selected function displays pseudocode, assembly and useful references with engine/version/input identity.
- A second function and a cross-reference can be reached through the UI. Long import, missing engine, invalid target, unsupported format, timeout, reconnect and partial output produce truthful results.
- Scope is enforced in the backend; untrusted code strings render as text; writes/dynamic actions cannot be triggered by merely browsing the full tool catalogue.
- A component can be selected into a real reuse review with source/licence/dependency evidence, destination and verification plan; export never relabels unknown rights as permitted.
- Compare the adapted interface with the pinned donor and AnisGuard theme. Verify real wheel/keyboard scrolling and reachable controls at normal, short and narrow sizes using the available rendered test transport.
- Preserve recoverable preimages, exact copied-file hashes/notices and a drift-refusing reversal. Focused tests and independent code/security review cover the connected server/UI path.
- Report implemented, integrated, locally qualified and owner-accepted states separately. Leave this expansion open until the promised usable workflow and any required owner acceptance are established.

## Decision and next work

**Next concrete work: finish the complete donor-console dependency and execution review, then integrate a contained version with the
existing SourceLens REA/Ghidra path under the repository's preview/receipt/reversal controls.** Do not first install a large set of
decompilers or replace the existing source-mapping capability. After that first usable path is qualified, choose one additional format or
measured engine improvement from real owner use.

Open questions are limited to the exact forgotten-tool identity, the current installed native-provider behaviour, donor coupling/authority
gaps, and performance/output quality on this machine. None requires abandoning the preferred first integration. This document records
research and the planned acceptance boundary; it does not claim code adoption, a successful native run, complete reconstruction, or owner
acceptance.
