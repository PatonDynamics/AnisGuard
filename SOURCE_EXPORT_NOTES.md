# Developer source candidate

This tree contains application source, developer tests, CI and build inputs. It has no Git history and omits private local configuration, recovery records, diaries, closure receipts and owner acceptance evidence. The generated Work Plan reports that owner programme as unavailable.

This is a local review candidate. It is not a publication, licence, privacy, credential or owner-acceptance clearance. Rebuild generated views from the projected capability ledger before making source changes. The Work Plan lists the engineering task register but omits owner completion counts and the active private programme because that evidence is unavailable here.

## Developer checks

Run `python3 scripts/generate_capability_docs.py --check`, `mkdir -p release-bundle/source-build` then `ANISGUARD_NATIVE_ARTIFACT_PATH=release-bundle/source-build/gem-core bash scripts/ci.sh native` (builds the native runtime at `release-bundle/source-build/gem-core` and runs the core tests), and `python3 -m pytest -q`. Frontend checks use `npm ci`, `npm run lint`, `npm test`, and `npm run test:ui`. Node.js and the Playwright browser runtime are required for the frontend checks. The source tree intentionally has no Git history; Git-diff CI checks require a disposable initialized checkout.

## Client configuration template

See `examples/client-config/codex-config.toml.template`. Replace its explicit placeholder with your own checkout path and set `ANISGUARD_REPO_ROOT` to that same repository. Do not reuse a working configuration from another machine.
