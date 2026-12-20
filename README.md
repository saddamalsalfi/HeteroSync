<p align="center">
  <img src="heterosync/desk/web/mark.svg" width="68" alt="">
</p>
<h1 align="center">HeteroSync</h1>
<p align="center"><strong>Inspect the schema. Replay the changes. Verify the replica.</strong></p>
<p align="center">
  <a href="https://github.com/saddamalsalfi/HeteroSync/actions/workflows/verify.yml"><img src="https://github.com/saddamalsalfi/HeteroSync/actions/workflows/verify.yml/badge.svg" alt="Verify HeteroSync"></a>
  <a href="https://doi.org/10.5281/zenodo.25433615"><img src="https://zenodo.org/badge/DOI/10.5281/zenodo.25433615.svg" alt="HeteroSync 0.6.0 DOI: 10.5281/zenodo.25433615"></a>
  · <a href="pyproject.toml">Python 3.12+</a>
  · <a href="LICENSE">MIT</a>
  · <a href="docs/guide.ar.md">الدليل العربي</a>
</p>
<p align="center">
  <a href="#try-it-offline">Quick start</a> ·
  <a href="docs/console.md">Console</a> ·
  <a href="docs/UDMSR.md">UDMSR integration</a> ·
  <a href="#reproduce-the-lab">Research lab</a> ·
  <a href="docs/DEVELOPMENT.md">Development</a> ·
  <a href="CITATION.cff">Cite</a>
</p>

**HeteroSync** is a research prototype for one-way database synchronization. It separates three questions: what the source contains, which differences need review, and whether the replica matches the source after a change. The Arabic and English console manages up to **32 pairs per profile**.

| Source | Destination | What runs |
| --- | --- | --- |
| SQLite 3 | SQLite 3 | Local journal replay and reconciliation on prepared pairs |
| SQL Server 2022 | MySQL 8.4 or 8.0.43 | [Schema preview, selected tables, verified snapshot and keyed refresh](docs/schema-sync.md) |
| SQL Server 2022 | MySQL 8.4 or 8.0.43 | Change Data Capture (CDC) for the dedicated parent–child schema |
| Other catalog entries | — | Reference information only; not additional replication adapters |

**0.8.0 · local preview.** Choose one SQL Server → empty MySQL pair and use **Inspect & continue**. Review columns, estimated rows, foreign keys and proposed DDL before approving any write. This path needs no CDC and never modifies the source. A refresh scans the full selection and applies changes to keyed tables only. It is not a continuous replication stream.

The dedicated CDC and SQLite transports still copy **`hs_parent` and `hs_child` together**. The source owns the replica, including deletions. Independent target writes are not merged.

An interrupted initial copy may qualify for [Verify & resume](docs/schema-sync.md#verify-and-resume). Recovery requires explicit approval and inserts only missing rows.

For computed columns, [review dependencies and choose how to verify values](docs/schema-sync.md#computed-columns) before approving a copy, resume or refresh.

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

For live connections, install the [optional drivers](requirements.txt) and Microsoft ODBC Driver 18 for SQL Server. Read the [live setup and recovery notes](docs/live.md) before preparing **new, isolated databases**. The console does not create tables. Preserve the original stream identifier when resuming.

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

> Al-Slfi, S. (2026). *HeteroSync: One-way database replication and compatibility research* (v0.6.0) [Software]. Zenodo. [https://doi.org/10.5281/zenodo.25433615](https://doi.org/10.5281/zenodo.25433615)

The badge and version DOI above identify [archived v0.6.0](https://github.com/saddamalsalfi/HeteroSync/releases/tag/v0.6.0), not this local preview. The [concept DOI](https://doi.org/10.5281/zenodo.25433614) identifies HeteroSync across versions. Cite the UDMSR snapshot separately if you used it.

Created by [Saddam Al-Slfi](AUTHORS.md). Use [CITATION.cff](CITATION.cff) and record the commit, software version, catalog revision and test environment. [UDMSR](https://github.com/saddamalsalfi/UDMSR) is the separate metadata research repository. Its [archived release](https://doi.org/10.5281/zenodo.25432581) is **not** a DOI for HeteroSync or a replacement for its runtime catalog.

[Contributing](CONTRIBUTING.md) · [Change history](CHANGELOG.md) · [Security](SECURITY.md) · [MIT license](LICENSE) · [Data sources and notices](NOTICE.md)
