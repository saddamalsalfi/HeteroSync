# Developing HeteroSync

Use CPython 3.12 from a clean checkout. Examples below run from its root. The installed command uses the **launch directory** for private work. Do not run tests with assertions disabled.

```sh
python -m venv .venv
# Activate .venv (Windows: .venv\Scripts\Activate.ps1; POSIX: . .venv/bin/activate)
python -m pip install -e ".[live]"
python -m heterosync --version
python scripts/checksums.py
python -m unittest discover -s tests -v
python -m heterosync.lab runs/dev-check
python -m heterosync.audit runs/dev-check
```

Install OpenSSL for the loopback experiment. Database servers and passwords are not used by this sequence. Unit tests exercise temporary SQLite pairs, mocked drivers and a loopback HTTP session. Lab case 19 deliberately terminates two child workers inside a temporary directory. Do not combine the two test counts into a production success rate.

## Stable paths

The package version lives in [__init__.py](../heterosync/__init__.py). Keep version numbers in releases and compatibility contracts, not in directory names.

| Former location | Current location or command |
| --- | --- |
| `HeteroSync-V0.5/` | `HeteroSync/` |
| `sync05/` | [heterosync/](../heterosync) — e.g. `python -m heterosync.desk` |
| `sql05/` | [heterosync/sql/replication/](../heterosync/sql/replication) |
| `queries/` and `schema.sql` | [heterosync/sql/discovery/](../heterosync/sql/discovery) and [catalog.sql](../heterosync/sql/catalog.sql) |
| `HeteroSync-v0.4.sqlite` and `reference/` | [heterosync/reference/](../heterosync/reference) for the seed, `runs/catalog.sqlite` for private work |
| `heterosync.py`, `catalog04.py`, `coverage04.py` | `heterosync.metadata`, `heterosync.catalog`, `heterosync.coverage` |
| `pair80.py`, `live_local80.py` | `heterosync.local_pair`, `heterosync.live_mysql80` (MySQL build-specific) |
| `test_*.py` | [tests/](../tests) |
| Root guides and local archives | [docs/](../docs) and private workspaces kept outside source control |

The console keeps saved profiles in its existing per-user store. Do not copy an old catalog with observations over the packaged seed. Back up the original and pass its path explicitly via `--catalog` for separate metadata work. Reuse the original epoch and verify the stored fingerprint before resuming a pair. The SQLite journal and live CDC fingerprints retain their original contract identifiers.

## Components

- [Knowledge provider](../heterosync/knowledge) verifies the [UDMSR snapshot](UDMSR.md) and resolves exact version scopes. Keep the signedness checks, negative tests and private-store boundaries intact. Use `HS_UDMSR_OFFLINE=1` to run without downloads.

- [Universal planner](../heterosync/universal_plan.py) resolves version scopes, reviews type pairs and binds the approved plan. [SQL adapters](../heterosync/universal_sql.py) own sessions and dialects. [Relationship planning](../heterosync/universal_relations.py) is separate from [row transfer and audit](../heterosync/universal.py) and [range readers](../heterosync/universal_parallel.py).
- [Probes](../heterosync/desk/connections.py) and [target provisioning](../heterosync/desk/provision.py) have different permissions. Test unsupported versions, stale approvals, partial coverage and interrupted commits before extending adapters.
- [metadata](../heterosync/metadata.py) persists discovery snapshots. [MICA](../heterosync/mica.py) compares approved snapshots and [plan](../heterosync/plan.py) records decisions and resume guards.
- [engine](../heterosync/engine.py) checks transaction boundaries and applies changes. The [SQLite transport](../heterosync/local.py) and [CDC reader](../heterosync/cdc.py) feed that engine.
- The [console controller](../heterosync/desk/control.py) binds an inspection to a job. An adapter must be registered in both the catalog and the implementation. Directory entries are not executable routes.
- Keep user databases, profiles, server identities, certificates, dumps and research outputs out of tracked files. Only update the seed after reviewing provenance and running integrity and foreign-key checks. Refresh its manifest with `python scripts/checksums.py --update` and review the diff.

## Snapshot regression checks

[Stage review](../heterosync/stage_review.py) validates existing objects. [Foreign key installation](../heterosync/foreign_keys.py) schedules independent groups under the coordinator lock. [Reader ownership](../heterosync/streams.py) keeps cleanup failures from obscuring the primary exception. [Lookup projection](../heterosync/lookup_projection.py) accepts a closed grammar and builds new SQL from checked metadata. Never execute module text or use a table name as an optimization switch.

Run these suites before changing the specialized path:

```sh
python -m unittest tests.test_stage_review tests.test_foreign_keys tests.test_streams -v
python -m unittest tests.test_lookup_projection tests.test_computed tests.test_schema_parallel -v
```

For live regression tests, use isolated servers and synthetic fixtures. Interrupt after some constraints, confirm that unknown relationships block adoption and check that a valid retry reuses existing keys. Include NULLs, repeated header rows, missing details and ambiguous lookups. Compare against native values. Measure sampling, projection, target comparison and publication separately; a source-only timing is not transfer throughput.

## Packaging and release

Build with `python -m pip install build` then `python -m build`. Install the wheel in a separate virtual environment, change into a new directory, and repeat the info, demo and lab commands. Verify that the wheel includes the reference seed, SQL files, report template and web resources but no workspaces.

Run `python scripts/check_release.py` to check the version, documentation links and GitHub metadata in a clean source tree. Follow the [release checklist](releases/0.10.0.md#release-verification) and distinguish offline checks from the optional Docker smoke test. Do not use production data to reproduce the examples.

Before tagging, check [CITATION.cff](../CITATION.cff), [changes](../CHANGELOG.md), tests and package metadata against the selected commit. Review the [repository description and topics](../.github/repository.json) separately. Preserve upstream notices. Version changes must not silently change the fingerprint used to resume a live stream.
