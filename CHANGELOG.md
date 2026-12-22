# Change history

## 0.10.0 — 2026-12-22 · Adaptive verification and snapshot recovery

[Upgrade and recovery](docs/releases/0.10.0.md) · [Compare with v0.9.0](https://github.com/saddamalsalfi/HeteroSync/compare/v0.9.0...v0.10.0)

### SQL Server → MySQL snapshots

- Recognize a single interrupted staging group with partially installed foreign keys when the original plan, approved table IDs, prefix and server metadata match. Review installed and pending keys, search by staging name and confirm recovery separately.
- Check existing constraints, generated supporting indexes and orphan rows. Require complete row parity for constrained stages. Group missing keys into one ALTER per child and schedule independent groups in parallel; preserve completed stages if constraint installation stops.
- Recognize eligible conditional scalar lookups by function structure rather than object name. Check code pages, cardinality and native samples before a shared grouped read. Keep unsupported expressions native and stop if results become ambiguous during execution.
- Use disjoint integer-key ranges for eligible native computed rows during constrained preflight. Keep whole-table window, pre-aggregation and lookup projections intact. Retain per-range evidence for snapshot verification.

### Reader reliability and diagnostics

- Buffer bounded MySQL pages during integer-key comparison so a slow SQL Server projection does not leave a large unread result on the socket. Close nested readers before their sessions, including on cancellation and copy errors.
- Avoid draining dead MySQL sockets or masking the original driver failure with a second cleanup error. Distinguish lost connections, timeouts and constraint lock failures in the English and Arabic console.
- Show preflight strategy, worker activity, verified keys, ALTER batches and recovery position. Counts are diagnostic, not authorization to skip data.

### Compatibility

Universal Engine 2.0, the built-in catalog policy 0.4 and UDMSR 1.0.1 are unchanged. No source index, schema migration, automatic resume or change to CDC and journal identities is required. Stop the old console before switching versions. Back up private workspaces and request a new inspection.

## 0.9.0 — 2026-12-22 · Universal Multi-Engine Synchronization Engine 2.0

[Upgrade and verification](docs/releases/0.9.0.md) · [Compare with the previous GitHub release](https://github.com/saddamalsalfi/HeteroSync/compare/v0.6.0...v0.9.0)

### Added

- Preview and approve one-way transfers across Oracle, PostgreSQL, SQL Server, MySQL and SQLite. Probe trusted ODBC server DSNs for compatible transfers into existing tables.
- Resolve registered Oracle and PostgreSQL major versions before looking up exact directional families in the pinned UDMSR snapshot. Separate rule matches from local conversion approvals. Reject unsafe precision changes.
- Verify keyed inserts and optional updates; copy keyless tables to empty targets or check duplicate and NULL multiplicities against existing content. Never delete extra rows on the universal route.
- Split eligible single-integer primary keys across bounded parallel readers. Keep one target writer. Review portable indexes and foreign keys separately.
- Offer durable checkpoints after verified tables. Re-plan and recheck committed work before resuming. Distinguish **Fully Completed**, **Partially Completed** and **Failed** using coverage and execution state.
- Test a target server before selecting a user database. Require separate confirmation for database creation on PostgreSQL, SQL Server and MySQL or a new SQLite file.
- Add disposable PostgreSQL connection and transfer labs, synthetic integration exercises and Arabic/English console guidance.

### Changed and fixed

- Use catalog cost, optional cached SQL function counters and measured range times to schedule the specialized SQL Server → MySQL copy. Show throughput, estimates, function activity and advisory indexes.
- Pre-aggregate eligible averages, conditional counts and running balances after compatibility and sample checks. Retain native execution and independent fresh-source verification.
- Look up a per-user public MySQL leaf certificate only if the workspace PEM is absent. A broken or mismatched workspace certificate still fails verification. The pin is independently configured.

### Compatibility

The [universal route](docs/universal.md) does not start continuous replication. Prepared journal and CDC routes keep their original stream fingerprints. The catalog policy remains 0.4 and the reference stays at UDMSR 1.0.1. Earlier job records do not gain retrospective coverage guarantees.

The following 0.7.x and 0.8.0 entries are **development milestones** included since v0.6.0, not separate GitHub releases.

## 0.8.0 — computed-column-aware transfers

- Identify runtime projections and their visible SQL function, view and table dependencies. Do not evaluate functions during catalog review.
- Skip source projection for empty recovery stages. Recheck emptiness before the first insert. Never skip target readback.
- Add job-local verification against captured source values for runtime computed columns, with optional fresh source verification. Keep standalone comparison independent.
- Use smaller ranges and early fetch progress for expensive projections. Show active table names, preflight counters and timing in Arabic and English.

## 0.7.2 — verified staging recovery

- Recognize a single interrupted pre-constraint staging batch and bind it to the local job history and original plan.
- Add a separate **Verify & resume** approval in both languages. Check canonical definitions and row multisets, then insert only missing occurrences. Do not overwrite conflicting rows.
- Keep retained tables outside new-table cleanup. Verify the full result before publishing. See [recovery boundaries](docs/schema-sync.md#verify-and-resume).

## 0.7.1 — parallel copy and comparison

- Split large integer primary-key tables by range and run independent copy and comparison processes.
- Use an ordered row merge for single integer keys. Retain duplicate-aware digest comparison for other tables.
- Expose worker limits, completed work units, estimated rows and throughput. Preserve the single-transaction refresh path.

## 0.7.0 — selected-table snapshots

- Inspect one SQL Server database against an empty MySQL destination without assuming the CDC lab schema.
- Review keys, dependencies, mappings and staged DDL in Arabic or English. Explicitly approve a table selection and target.
- Verify copies before publication; compare or refresh a managed replica by primary key without enabling CDC. See [limitations](docs/schema-sync.md).

## 0.6.0 — verified UDMSR integration

- Retrieve pinned UDMSR 1.0.1 from GitHub or Zenodo on first use, or import a matching local SQLite file. Verify before replacing the cache.
- Review exact source and destination type mappings in Arabic or English. Keep connector permissions and private profiles separate.
- Enrich discovery reports, bind new plans to the reference fingerprint and retain rule evidence. Preserve existing transport contracts.
- See the [integration guide](docs/UDMSR.md) for offline use and separately approved manifest updates.

## 0.5.0 — repository organization

- Use a single installable `heterosync` package, stable SQL and reference paths, and a dedicated test directory.
- Separate the runtime seed from private metadata workspaces and remove the dependency on dated local reports.
- Retain the bilingual multi-pair console, SQLite journals, restricted SQL Server CDC to MySQL adapters, MICA planning and the 25-case lab.
- Supply site-specific pins, identities and stream settings at runtime. Keep versioned transport fingerprints unchanged.
- Add Windows and Linux CI, packaged resources and [migration notes](docs/DEVELOPMENT.md).

## 0.4 — metadata and planning

Discovery, reviewed snapshots, numeric domains, compatibility plans and resume guards. The catalog revision remains independent of the application version.
