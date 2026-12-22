<p align="center">
  <img src="heterosync/desk/web/mark.svg" width="68" alt="">
</p>
<h1 align="center">HeteroSync</h1>
<p align="center"><strong>Review the mapping. Transfer the rows. See exactly what was verified.</strong></p>
<p align="center">
  <a href="https://github.com/saddamalsalfi/HeteroSync/releases/tag/v0.10.0"><strong>v0.10.0</strong></a> ·
  <a href="https://github.com/saddamalsalfi/HeteroSync/actions/workflows/verify.yml"><img src="https://github.com/saddamalsalfi/HeteroSync/actions/workflows/verify.yml/badge.svg?branch=main" alt="Verify HeteroSync"></a>
  <a href="https://doi.org/10.5281/zenodo.25433614"><img src="https://zenodo.org/badge/DOI/10.5281/zenodo.25433614.svg" alt="HeteroSync concept DOI, all versions"></a>
  · <a href="pyproject.toml">Python 3.12+</a>
  · <a href="LICENSE">MIT</a>
  · <a href="docs/guide.ar.md">الدليل العربي</a>
</p>
<p align="center">
  <a href="#try-it-offline">Quick start</a> ·
  <a href="docs/releases/0.10.0.md">Upgrade</a> ·
  <a href="docs/universal.md">Universal 2.0</a> ·
  <a href="docs/console.md">Console</a> ·
  <a href="docs/UDMSR.md">UDMSR integration</a> ·
  <a href="#reproduce-the-lab">Research lab</a> ·
  <a href="docs/DEVELOPMENT.md">Development</a> ·
  <a href="CITATION.cff">Cite</a>
</p>

**HeteroSync** is a research prototype for one-way database synchronization. Its Arabic and English console previews the schema, flags risky type conversions and reports which tables, columns, rows and relationships were verified. Save up to **32 pairs** per profile. Review one pair at a time for a universal transfer.

**New in [0.10.0](docs/releases/0.10.0.md):** resume a matching SQL Server → MySQL snapshot even after some foreign keys are in place. HeteroSync checks the existing rows and relationships before it adds missing keys. Eligible computed columns can share a grouped query instead of repeating the same join for every row.

> **Seeing `_hs_stage_` tables?** Keep them intact. Choose **Inspect & continue** on the original pair, review the planned names and use [Verify & resume](docs/schema-sync.md#verify-and-resume) only when offered. The table count alone does not establish that a snapshot is complete.

The application version is independent of the [Universal Multi-Engine Synchronization Engine 2.0](docs/universal.md) and the [UDMSR 1.0.1 reference](docs/UDMSR.md).

## Choose a workflow

| Goal | Console path | Contract |
| --- | --- | --- |
| Transfer ordinary tables across supported databases | **Universal preview** | [One-way transfer](docs/universal.md) between Oracle, PostgreSQL, SQL Server, MySQL and SQLite. Updates require approval. Extra rows are never deleted. |
| Try another SQL engine | **Catalog → ODBC** | A trusted, compatible transactional server DSN and pre-created targets. Unknown structure coverage prevents a full result. |
| Build or refresh a managed MySQL replica | **Inspect & continue** | [SQL Server 2022 → MySQL 8.4 or 8.0.43](docs/schema-sync.md). Staged snapshot, recovery and keyed refresh. Refresh can apply deletes. |
| Replay changes continuously | **Inspect & continue → Continuous sync** | Only initialized [SQLite journal pairs](databases/README.md) or [SQL Server CDC → MySQL](docs/live.md) for `hs_parent` and `hs_child` together. Deletions propagate. |

A directory entry is not an executable adapter. A successful connection test does not approve a transfer. **Pause external writes and schema changes** for the entire snapshot and verification. Back up the target before use.

### When verification takes longer than copying

Open **DDL** to see which source columns are computed on read. With **Adaptive** enabled, HeteroSync checks eligible lookups against native sample values and rejects ambiguous joins. The console distinguishes [set-based reads and parallel range checks](docs/schema-sync.md#conditional-lookup-projections) from ordinary sequential checks. Select **Fresh source read** for an independent native verification. Processing time depends on the source queries and data distribution.

### Read the result

| Universal job | Interpretation |
| --- | --- |
| 🟢 **Fully Completed** | All visible source tables, columns and rows verified; discovered indexes and foreign keys covered; no extra rows in transferred tables. This does not imply a UDMSR rule for every column. |
| 🟠 **Partially Completed** | Approved work finished, but coverage has gaps. Check exclusions, extra rows and structures in **Job details**. |
| 🔴 **Failed** | Execution hit an error. Inspect the commit state and checkpoints before retrying. Stopped and interrupted jobs remain distinct. |

## Try it offline

Use CPython 3.12. The demo requires neither database servers nor third-party packages. Set `HS_UDMSR_OFFLINE=1` for a strictly offline console. From the repository root:

```sh
python -m heterosync info
python -m heterosync.demo databases/tutorial
python -m heterosync desk
```

The demo creates a new pair, moves a child to a different parent, then deletes the old parent. Look for **one matched row per table** and zero missing, extra or different rows. Choose a fresh folder to repeat it.

In the console choose **SQLite 3** on both sides. Browse to `tutorial/source.sqlite` and `tutorial/target.sqlite`, inspect the pair, then compare it. The Windows launcher is [Start-HeteroSync.cmd](Start-HeteroSync.cmd). Keep its private session link to yourself.

[![HeteroSync connection settings with independent source and target selectors](docs/assets/console-en.png)](docs/console.md)

[Arabic console preview](docs/assets/console-ar.png) · [Multiple pairs, profiles and job controls](docs/console.md)

### Trying another database

Install optional drivers with `python -m pip install -r requirements.txt`. SQL Server also needs Microsoft ODBC Driver 18. Restart the console. For a disposable PostgreSQL 16 lab, run Docker with the `postgres:16-alpine` image available locally:

| Launcher | Use | Loopback endpoint |
| --- | --- | --- |
| [Start-PostgresLab.cmd](Start-PostgresLab.cmd) | Test login and browsing as `hs_reader` | `127.0.0.1:55432/hs_lab` |
| [Start-UniversalLab.cmd](Start-UniversalLab.cmd) | Transfer synthetic data as `hs_writer` | `127.0.0.1:55433/hs_transfer` |

Use a temporary password and keep the lab window open. **Closing the lab discards its data.** For a first transfer:

1. Confirm the [verified UDMSR cache](docs/UDMSR.md) with `python -m heterosync reference status`. Universal preview requires it.
2. Select **+ → Transfer lab · SQLite → PostgreSQL**, choose a source file under `databases/` and test both connections. To provision a separate empty destination, use **Target engine → Test server → Create database** first.
3. Choose **Universal preview**, select parent tables before children and review conversions, proposed DDL and exclusions. Approve only the requested changes. Check **Activity log → Job details** after the run.

See the [operator guide](docs/universal.md) for the read-only preview, approvals, recovery and a self-contained [round-trip test](scripts/engine2_smoke.py). For Oracle and DSNs, see [connection profiles](docs/console.md#connection-profiles).

## Verified metadata from UDMSR

The first console launch or workspace initialization checks for [UDMSR 1.0.1](https://doi.org/10.5281/zenodo.25432581). If missing, it tries GitHub and then Zenodo, validates the archive and SQLite snapshot, and caches it under `runs/reference/`. A valid cache works offline. If neither source is available the built-in catalog remains usable.

Select SQL Server 2022 and MySQL 8.4, open **Catalog → Pair mappings**, and search for `tinyint`. Review the signed and unsigned targets separately. Rules describe risks, conditions, evidence and alternatives, not permission to write.

```sh
python -m heterosync reference status
python -m heterosync reference rules 1 2 --type tinyint
```

[Offline installation, refresh and version selection](docs/UDMSR.md) · [Pinned manifest](heterosync/reference/udmsr.json)

## Inspect before replicating

Run `python examples/demo.py` for an isolated metadata change report, or `python examples/plan_demo.py` to see an approved snapshot pair become incompatible after a key changes. Each example creates a separate local workspace. To work with your own metadata:

```sh
python -m heterosync init
python -m heterosync.metadata status
python -m heterosync.metadata scan sqlite tutorial --file databases/tutorial/source.sqlite
python -m heterosync.metadata report 1 runs/review.json
```

Run `init` **once**. It copies the [catalog seed](heterosync/reference/README.md) into `runs/catalog.sqlite` without overwriting existing work. Replace `1` with the actual scan ID. A planner decision does not authorize replication. See [discovery and planning](docs/planning.md).

For live connections, install the [optional drivers](requirements.txt) and Microsoft ODBC Driver 18 for SQL Server. Read the [live setup and recovery notes](docs/live.md) before preparing **new, isolated databases**. Connection tests do not create tables. Schema and universal transfers require explicit approval. Preserve the original stream identifier when resuming.

## Reproduce the lab

```sh
python -m unittest discover -s tests -v
python scripts/checksums.py
python -m heterosync.lab runs/trial
python -m heterosync.audit runs/trial
```

Use an unused trial directory, an OpenSSL executable with `req -addext`, and a system that permits local loopback connections. For the complete driver-dependent test suite, install `requirements.txt`. Open `runs/trial/HeteroSync-Matrix-AR.html` for the interactive matrix. The audit cross-checks the raw evidence, JSON, HTML and SQLite reports.

The [25 cases](heterosync/cases.json) comprise 16 SQLite experiments, four simulations, two metadata checks, two injected failures and one loopback TLS test. **They do not measure live SQL Server or MySQL performance.** Each database pair commits independently; a failed group is not a distributed rollback.

## Project map

| Path | Purpose |
| --- | --- |
| [heterosync/](heterosync) | Replication, CDC, discovery, planning, command-line tools and lab |
| [heterosync/desk/](heterosync/desk) | Loopback web console, job control and bilingual interface |
| [heterosync/sql/](heterosync/sql) | Discovery queries, catalog schema and replication setup |
| [heterosync/reference/](heterosync/reference) | Read-only catalog and reference inputs |
| [databases/](databases) · `runs/` | Private SQLite pairs and workspace outputs; not published |
| [docs/](docs) · [examples/](examples) · [tests/](tests) | Operation, reproducible examples and regression checks |

## Research and contribution

> Al-Slfi, S. (2026). *HeteroSync: One-way database replication and compatibility research* (v0.10.0) [Software]. [GitHub release](https://github.com/saddamalsalfi/HeteroSync/releases/tag/v0.10.0).

The [concept DOI](https://doi.org/10.5281/zenodo.25433614) covers all HeteroSync releases. For reproducibility, use the version DOI from the corresponding Zenodo record when available. [10.5281/zenodo.25433615](https://doi.org/10.5281/zenodo.25433615) identifies **v0.6.0 only**; [10.5281/zenodo.25511850](https://doi.org/10.5281/zenodo.25511850) identifies **v0.9.0 only**. Cite UDMSR separately.

Created by [Saddam Al-Slfi](AUTHORS.md). Use [CITATION.cff](CITATION.cff) and record the commit, software version, catalog revision and test environment. [UDMSR](https://github.com/saddamalsalfi/UDMSR) is the separate metadata research repository. Its [archived release](https://doi.org/10.5281/zenodo.25432581) is **not** a DOI for HeteroSync or a replacement for its runtime catalog.

[Contributing](CONTRIBUTING.md) · [Change history](CHANGELOG.md) · [Security](SECURITY.md) · [MIT license](LICENSE) · [Data sources and notices](NOTICE.md)
