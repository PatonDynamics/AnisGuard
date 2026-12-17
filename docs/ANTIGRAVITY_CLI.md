# Optional Antigravity CLI

Open Advanced controls → **ANTIGRAVITY CLI · OPTIONAL**. The switch permits
AnisGuard to install and check the CLI; it defaults off. CHECK CLI verifies the
pinned binary, version and advertised flags offline. Turning the switch off
blocks installation and checks and keeps the downloaded binary for recovery.
It does not cancel any independently started Antigravity work.

This first integration supports the Python backend on Linux x64. Offline
checks require `bubblewrap`; other platforms and the PowerShell fallback report
unavailable. The switch does not connect task dispatch or approval forwarding.
Account identity, entitlements, model execution and billing remain untested.

**CHECK MODELS & QUOTA** explicitly runs the supported `models` and `/usage`
metadata commands with networking. It displays the catalogue size and quota
responses; the management command also returns the model IDs. It sends no
generation prompt. A quota response does not establish
account identity or prove which provider model will execute a task. No check
runs automatically when the page opens. The binary is hash-verified before and
after each check; a temporary isolated CLI profile disables telemetry and
credits, while the host filesystem remains read-only. Existing desktop profiles
are preserved. Raw command output and account details are not displayed.

REVIEW INSTALL shows the exact version, URL, checksum and application-owned
target before INSTALL REVIEWED CLI downloads anything. No installer runs at
startup, deployment, repair, panic or upgrade. Installations use the pinned
official archive's SHA-512 and binary SHA-256, refuse unknown existing bytes,
preserve pending failure receipts and never run the bootstrap's shell setup.
New releases require a separately reviewed pin; no automatic updater runs here.
The binary is optional local state and is not redistributed in AnisGuard packages.

The explicit management command is also packaged:

```sh
python3 scripts/antigravity_cli.py status
python3 scripts/antigravity_cli.py preview-install
python3 scripts/antigravity_cli.py install --acknowledge-preview agy-EXACT_PRINTED_ID
python3 scripts/antigravity_cli.py probe
python3 scripts/antigravity_cli.py connection
```

The command-line installer requires its exact preview acknowledgement but does
not require the UI switch; invoking that explicit command authorizes installation.
`probe` and `connection` use the saved switch. The managed path is relative to the AnisGuard app:
`.agents/runtime/antigravity-cli/1.4.2/agy`. No PATH, desktop launcher, client
profile, credentials, peer repository or memory is changed. Disable the option
to deactivate this integration; preserve its receipt before any future removal.

Google's [headless contract](https://antigravity.google/docs/cli/headless/)
documents prompt/result streams. Approval control messages are unsupported on
that stream, and an unapproved tool can be soft-denied despite exit status zero.
Do not use that exit status as task acceptance or feed the stream guessed
approval responses. The [SDK permission callback](https://antigravity.google/docs/sdk/policies/)
is a separate supported integration point; its documented Gemini API credentials
do not establish access to the desktop subscription or its model dropdown.

The project's Antigravity `PreToolUse` review guard and `PostInvocation` save
reminder are separate from the detached Codex compaction controller. This option
changes none of them. Existing liaison reservations, scoped task ownership,
independent review and duplicate refusal remain the basis for a future worker
adapter. See [the liaison host](ANISGUARD_LOCAL_LIAISON_HOST.md).
