# AnisGuard documentation review

**20 December 2026 · Paton Dynamics · [Build reviewed](https://github.com/PatonDynamics/AnisGuard/tree/36293cd3775074669c9038cd32f2696b0e527a6f)**

## 1. Close the gap between finding a file and finding the answer

**Start here.** The follow-up below reached the right guide, but the first excerpt began at the editor settings section. That matters to a new user trying to check a preference without writing anything.

| Question tested on the 74-document copy | First result | What we verified |
|---|---|---|
| I clicked Save Choices. Why did nothing change in my project? | [Live settings, lines 8–21](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_LIVE_SETTINGS.md#L8-L21) | The excerpt explains the default save and the live-apply exception. A fresh process returned the same evidence packet. |
| How do I apply saved workflow settings to one project without changing the others? | Same live settings section | The excerpt includes the single-project requirement. |
| How do I check saved, applied and running settings without changing anything? | [User processes, line 99](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_USER_PROCESSES.md#L99) | The excerpt concerns the VS Code optimiser. A separate direct read of [line 39](https://github.com/PatonDynamics/AnisGuard/blob/36293cd3775074669c9038cd32f2696b0e527a6f/docs/ANISGUARD_USER_PROCESSES.md#L39) confirmed the read-only control. |

**Proposed documentation change.** Give “Check saved, applied and running settings” a heading of its own in the user guide. Put **Refresh Settings State** in the first sentence. Cross-link that paragraph from the live settings guide. Preserve the explanation of missing files and unsaved defaults.

**Acceptance check.** With the same document set and search mode, repeat the three questions and one unseen paraphrase before and after the change. Record which excerpts include the actual answer. If the relevant passage still falls outside the result, inspect chunk boundaries and ranking separately. Don’t assume a cause from a single query.

The walkthrough records a local test of the 3.5.0 native engine on Debian 13. It used a temporary copy of the documentation, lexical retrieval and read-only HeLa mode. It didn’t change a project setting. The guide’s Developer Reference gives the request parameters. Run the same checks against the full project before generalising.

## 2. Make the first run consistent across the repository

- **README and Linux guide.** Use the same three routes as the revised guide. Distinguish installing a release from compiling the engine. List Python’s minimum version beside Python. Keep package compatibility notes with the package route.
- **Windows guide.** Separate first installation from upgrade and recovery. Confirm the name of the dated ZIP, the checksum filename and the extracted folder in the actual release. Test the PowerShell fallback separately.
- **Client guide.** Lead with the current connection check. Keep the historical Codex and Antigravity diagnoses under troubleshooting. Link the setup instructions to the exact project and user-level changes shown by each client.
- **Project selection.** Check a working tree, an ordinary folder and two neighbouring projects. Confirm which controls appear in each case and whether a scan leaves files untouched.

**Acceptance check.** Someone unfamiliar with AnisGuard can choose the right instructions, open the dashboard, connect one project and show its exact path from both tools. Record OS, package, client version and where help was needed. The source build check covered compilation and native retrieval. Desktop launch, installer, live deployment and rollback still need direct testing.

## 3. Demonstrate continuity across sessions

Use a disposable project and a real decision the reviewer is comfortable sharing. Record the reason, the file it applies to and an unresolved question. Review the saved record, close the client and ask for the decision in a new session without supplying the answer.

**Acceptance check.** Capture the cited source and passage, the assistant’s interpretation, and any discrepancy. Repeat with a different project and an unrelated question. Record a missing result as missing. Keep raw private conversations out of the published example.

## 4. Review the guides and release them together

1. Ask a newcomer to follow one setup path without coaching. Ask a developer to reproduce the retrieval check and challenge the scope of each claim.
2. Check narrow-screen reading, heading links, search, keyboard navigation and whether a private link blocks an essential step. Render the Markdown in GitHub preview.
3. Decide where the four-section guide will live. Link to it from the README and preserve existing deep links, technical references and version-specific evidence.
4. Keep generated registers in sync through their source records. Review the final documentation-only diff and the files included in the next package before publication.

## Editorial references

[GitHub’s repository overview](https://docs.github.com/en/repositories/creating-and-managing-repositories/about-repositories) explains project history. [Git’s glossary](https://git-scm.com/docs/gitglossary) and [VS Code’s worktree guide](https://code.visualstudio.com/docs/sourcecontrol/branches-worktrees) distinguish the repository from its editable files. [Git’s path command](https://git-scm.com/docs/git-rev-parse) and [VS Code’s C++ setup guide](https://code.visualstudio.com/docs/languages/cpp) informed the checks readers can run before continuing.
