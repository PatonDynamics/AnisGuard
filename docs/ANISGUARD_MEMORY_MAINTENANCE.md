# Report-only memory maintenance

Run a bounded candidate and health report for one exact repository:

```sh
python3 scripts/librarian.py --json --repo /path/to/repository
```

The schema-1 `repository_memory_maintenance_report` reads only the repository's
`core_memory.md`, `episodic_memory.md` and `archival_memory.md`. It does not inspect
raw conversations, journals, shared global memory or neighbouring repositories.
It writes no memory, report file, scheduler state or receipt. Existing text-mode
commands and `--dry-run` remain available for compatibility.

The report exposes tier presence, byte size, SHA-256 of successfully read bytes,
current cap observation, candidate counts, bounded path/line/hash samples,
failures and coverage. Samples contain no headings, summaries or record bodies.
Missing tiers make coverage partial; invalid UTF-8, unreadable/nonregular files
and observed read drift produce a failed report and nonzero CLI exit status.
Linked memory directories and linked tier files are refused.

Each tier read is capped at 256 KiB; larger tiers expose their size but are not
read or hashed. Candidate scanning handles at most 128 recognised records per
tier, 2,048 archival pair comparisons and 20 output samples. Reaching input or
comparison bounds makes coverage partial; omitted output samples have an explicit
count. Hashes identify the observed bytes and are evidence for a later review,
not authorization to apply a change or protection from every concurrent writer.

Candidates are heuristic review suggestions. The standalone reporter has no
shared observation of the native runtime's current retention limits, so current
`cap_bytes`/`over_cap` are unknown and size-review proposals are unavailable.
The existing text scanner's 15 KiB episodic and 10 KiB archival thresholds are
separately named advisory `legacy_comparison` evidence. They do not generate
structured size-review candidates or imply a current native-cap breach. In
particular, valid native/lifecycle archival bytes can exceed 10 KiB without a
canonical hard-cap alarm. `gem-core.cpp` currently defines its episodic bound as
24 KiB; that source constant is not a shared runtime observation available to
this standalone report. The fixed 256 KiB read ceiling bounds scanning only,
not memory retention. Duplicate review uses the
existing greater-than-70% body-trigram overlap rule across legacy entries,
archived episodes and lifecycle archive headings. Scope-tag review applies only
to legacy `### Entry` records missing a hook; current typed records do not acquire
legacy tag suggestions. Counts cover recognised forms within the disclosed
limits; the report does not validate every memory format or replace native
memory health. Core is inventoried without proposing changes. No byte saving,
semantic equivalence, promotion, deletion or successful repair is inferred.

Linux scheduler preview exposes a separate `maintenance` field for its existing
librarian report job. When present, its proposed cadence is the existing hourly
cron expression `0 * * * *`, even when the sweep itself uses systemd. Inspection
reports registration only from verified owned state. The reviewed Linux runner
uses the bounded JSON mode. Existing manifest fields and admission checks remain
unchanged; changed source fingerprints still require the established explicit
review/apply path before an installed schedule can consume changed code.

Windows scheduler preview and inspection explicitly report
`windows_scheduler_has_no_librarian_job`. Its existing manifest supports only the
sweep; this source tranche does not register a maintenance task or add a worker.

Last run and next run remain `null` when timing/history has not been observed.
Scheduler candidate changes and failures also remain `null` until a report is
available; this differs from a report's observed empty candidate/failure lists.
The one-shot report records its own observation time, never fabricating scheduled
execution history from a log modification timestamp or an intended cadence.

`changes_applied` is always zero. The report needs no reversal and creates no
receipt. Any later durable transition uses the reviewed
`memory_lifecycle.py` preview/apply/reverse flow. Scheduler changes require their
own reviewed receipt and restoration path; reversing schedule definitions does
not undo jobs already executed. Actual OS scheduling, target Windows behavior,
persisted report history and owner acceptance remain separate unfinished work.
