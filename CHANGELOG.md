# Change history

## 0.5.0 — repository organization

- Use a single installable `heterosync` package, stable SQL and reference paths, and a dedicated test directory.
- Separate the runtime seed from private metadata workspaces and remove the dependency on dated local reports.
- Retain the bilingual multi-pair console, SQLite journals, restricted SQL Server CDC to MySQL adapters, MICA planning and the 25-case lab.
- Supply site-specific pins, identities and stream settings at runtime. Keep versioned transport fingerprints unchanged.
- Add Windows and Linux CI, packaged resources and [migration notes](docs/DEVELOPMENT.md).

## 0.4 — metadata and planning

Discovery, reviewed snapshots, numeric domains, compatibility plans and resume guards. The catalog revision remains independent of the application version.
