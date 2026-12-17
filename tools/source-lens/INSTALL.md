# Source Lens installation

The portable source package includes source, compiled adapters, pinned lockfiles
and licence notices. Node dependencies and optional native runtimes are separate;
they are not preinstalled in the release archive.

Use Node `^22.19.0 || ^24.11.0 || >=26.0.0` for both adapters and the full engine.
From the extracted repository root:

```sh
npm ci --prefix tools/source-lens --ignore-scripts --no-audit --no-fund --cache .codex/cache/npm
npm run build --prefix tools/source-lens
node tools/source-lens/dist/graph-cli.js --workspace /absolute/authorized/source --path src
```

The original bounded analyzer uses `scripts/source-lens.sh` or
`node tools/source-lens/dist/cli.js`. Its inspection controls are independent
from the optional full upstream engine.

Install the pinned full REA engine when required:

```sh
npm ci --prefix tools/source-lens/engines/rea --ignore-scripts --omit=optional --no-audit --no-fund --cache .codex/cache/npm
./scripts/source-lens.sh rea --version
```

This installs REA 7.1.0 from the lockfile integrity pin without lifecycle scripts
or optional Frida/native PTY dependencies. It does not register a service or
install globals. Full engine commands have their own upstream command effects;
use its help and explicit source selections. The graph command never invokes
these provider/runtime workflows.

Ghidra 12.2 and a full JDK 25 may be supplied separately. Their published archive pins
are recorded in `engines/rea/NATIVE_RUNTIME_PROVENANCE.json`; retain their complete
bundled licence/notice trees. The launcher recognizes exact local installations
under `engines/rea/.runtime/ghidra_12.2_PUBLIC` and `.runtime/jdk-25`, or the
caller-selected `GHIDRA_INSTALL_DIR` and `JAVA_HOME`. These optional runtime trees,
node_modules, caches and scratch data are excluded from portable distribution.
Run `./scripts/source-lens.sh rea doctor --provider ghidra --format json` to
check the installation actually present on the receiving machine.

`DISTRIBUTION_FILES.json` is an explicit package-relative allowlist. Only its
`files` array is portable; `source_only` identifies local tests and private
transfer/qualification provenance intentionally omitted from release packaging.
Do not populate an archive by recursively copying the development tool directory.
