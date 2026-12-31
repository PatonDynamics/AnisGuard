# Small Liaison activity viewer

The optional native viewer is a read-only companion to the **existing** Liaison
board, station and adapter journals. It does not replace the station, change
coordination, start providers or grant permissions. There is no global
installation or autostart.

## Open it from the existing Liaison station

Choose the repository in AnisGuard, open **Liaison station**, then click
**Floating view**. This uses the existing token-protected, loopback-only station
route. It opens the scoped viewer. The viewer keeps watching when you close
AnisGuard. Reopening AnisGuard and clicking **Floating view** brings the same
window back. Use **Close viewer** to stop watching. The Station runs its jobs
independently.

The button uses the current Linux backend. Linux package staging includes the
viewer and the Station's adapters. The local desktop needs system Python with
PyQt5 and an X11 display. Startup failures are reported in the Station.

## Optional direct launch on Linux

From the AnisGuard directory:

```sh
/usr/bin/python3 anisguard/liaison/liaison_activity_viewer.py --repo /absolute/project
```

Use the exact repository whose Liaison jobs you want to observe. An isolated
review workspace has its own journals; its activity will **not** appear merely
because the parent repository is selected. Add another `--repo /absolute/path`
to observe up to four explicitly chosen scopes. No home-directory scan occurs.

The small always-on-top window uses the installed PyQt5 package. It does not
need another Electron application. Click **Details** to expand the records,
**Less** to collapse, or **Hide to tray** when a system tray is available.
Closing this viewer does not cancel jobs. The native title bar allows moving the
window and resizing its borders. **Minimize** puts it in the taskbar, where it
can be restored. The window starts near the top-right of the available screen
and uses the main app's shared colours.

`--auto-show` (or its checkbox) opts into showing a running strip when the
Station starts an objective, including when the worker was already waiting in
the background. Hiding manually suppresses that activity period. The next
observed start can show the strip again without requesting keyboard focus.
The taskbar can restore it on desktops without a system tray.

## What the display means

- **Station** rows use `liaison_station.inspect`; their lifecycle events come
  from the existing station journal and include the request ID when recorded.
  The strip flags available approvals and requested reviews. The existing
  Station contains the controls and result details.
- **Direct journal** rows use the existing Codex, Antigravity and Peer Workstation
  `inspect` functions, so a direct adapter job is not silently omitted just
  because it has no station objective.
- Task/request identifiers, recorded state, lead label and **requested** model
  are shown. Lead labels are attestations, not authenticated identity. A
  requested model is not verified execution-model evidence.
- A journal saying `running` is **not a heartbeat** or proof that the proprietary
  app is currently executing. Observation timestamps and unavailable sources are
  explicit. Seeing an app window does not establish a Liaison connection.
- The projection is an allow-list. It excludes raw briefs, answers, commands,
  approval details, private reasoning and credentials. This first viewer is
  an activity/status view, **not a transcript of agent conversations**.
- Inspection is read-only. There are no approve, cancel, retry or dispatch
  buttons. Use the existing station's exact-context workflow for those actions.

Polling is sequential every five seconds, with a bounded snapshot subprocess,
byte limit and timeout. Closing clears pending polls, and current/nonterminal
rows take precedence over old completed history. It does not run GPU workloads, index scans or model
calls. At most 24 combined rows and 24 station events are displayed; omissions
are labeled. Snapshots are not written into a new event system.

## Verification and limits

Focused tests cover safe projection, wrong-scope refusal, unavailable sources,
deduplication, omission counts, visibility policy, empty-repo no-write behavior,
native Qt controls, keyboard scrolling and a real snapshot subprocess. Synthetic
Qt screenshots were inspected at collapsed and expanded sizes. These tests do
not prove the user's window manager actually honors always-on-top or no-focus
hints; those require a real desktop check. Linux/XFCE/X11 is the first target;
no Windows/macOS packaging or acceptance is claimed.
