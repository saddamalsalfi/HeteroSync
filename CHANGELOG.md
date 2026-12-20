# Change history

## Unreleased — adaptive computed-column transfers

- Pre-aggregate compatible average and conditional count functions by key in a single grouped query. Check REAL precision and compare sampled results before transfer. Show the source view, eligible columns and pre-aggregation progress in English and Arabic.

- Detect compatible running balances, compare sampled keys, and share SQL Server window sums. Keep native-only execution and independent fresh verification available.
- Use catalog cost, optional cached SQL function counters and observed range times for scheduling. Show rolling throughput, phase estimates, functions and advisory indexes in English and Arabic.
- Preserve target contracts, inspection approval, staged recovery and source read-only behavior.

## 0.8.0 — computed-column-aware transfers, local preview

- Identify runtime projections and their visible SQL function, view and table dependencies. Do not evaluate functions during catalog review.
- Skip source projection for empty recovery stages. Recheck emptiness before the first insert. Never skip target readback.
- Add job-local verification against captured source values for runtime computed columns, with optional fresh source verification. Keep standalone comparison independent.
- Use smaller ranges and early fetch progress for expensive projections. Show active table names, preflight counters and timing in Arabic and English.

## 0.7.2 — verified staging recovery, local only

- Recognize a single interrupted pre-constraint staging batch and bind it to the local job history and original plan.
- Add a separate **Verify & resume** approval in both languages. Check canonical definitions and row multisets, then insert only missing occurrences. Do not overwrite conflicting rows.
- Keep retained tables outside new-table cleanup. Verify the full result before publishing. See [recovery boundaries](docs/schema-sync.md#verify-and-resume).

## 0.7.1 — parallel local preview, unreleased

- Split large integer primary-key tables by range and run independent copy and comparison processes.
- Use an ordered row merge for single integer keys. Retain duplicate-aware digest comparison for other tables.
- Expose worker limits, completed work units, estimated rows and throughput. Preserve the single-transaction refresh path.

## 0.7.0 — local preview, unreleased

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
