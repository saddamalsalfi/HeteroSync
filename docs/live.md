# Live replication

The offline demo is the recommended starting point. Use a new, isolated SQL Server 2022 source with CDC and a MySQL InnoDB target. Only `hs_parent` and `hs_child` are replicated. The target must have a single owner. No schema migration, bidirectional merge or cross-database atomic commit is offered.

1. Install Microsoft ODBC Driver 18 for SQL Server and run `python -m pip install -r requirements.txt`. Use dedicated accounts and trust anchors. The [console](console.md) supports MySQL 8.4 and the separate 8.0.43 implementation; the generic CLI below targets 8.4.
2. Review [source.sql](../heterosync/sql/replication/source.sql) and [target.sql](../heterosync/sql/replication/target.sql) before applying them to **empty** databases. These are provisioning scripts, not migrations. Never point them at existing datasets.
3. Configure `HS_SRC_HOST`, `HS_SRC_DB`, `HS_SRC_USER`, `HS_SRC_PASSWORD`, `HS_DST_HOST`, `HS_DST_DB`, `HS_DST_USER`, `HS_DST_PASSWORD`, `HS_DST_CA` and `HS_EPOCH` privately. Supply ports through `HS_SRC_PORT` and `HS_DST_PORT` when needed. The epoch identifies a source lineage; reuse it only when resuming that lineage. Do not commit settings.
4. Run `python -m heterosync.live inspect` and review the identity and plan before approving it. Use `python -m heterosync.live --help` for command options. For initial copy and fenced verification, pause writers and wait for a newly captured [gate](../heterosync/sql/replication/gate.sql). A console comparison alone does not establish a CDC fence.
5. On a retention gap, schema change, uncertain checkpoint or unexpected fingerprint, stop and investigate. Preserve the last consistent state. Do not advance the checkpoint manually. See the [step-by-step Arabic protocol](live.ar.md) for bootstrap, verify, follow and recovery.

## Optional local research harness

The separate `python -m heterosync.local_pair` harness is for a Windows shared-memory SQL Server and a local MySQL **8.0.43** instance. It is not run in CI. Its prepare and smoke operations create databases. Use only a disposable research environment. This harness checks the host, TLS certificate and MySQL UUID; it does not infer them from an old run.

- Supply `HS_LOCAL_HOST`, `HS_LOCAL_UUID`, `HS_LOCAL_USER`, `HS_LOCAL_EPOCH` and the independently verified DER SHA-256 pin in `HS_LOCAL_PIN`. Put the matching public leaf at `runs/local/mysql-local.pem`. The local harness prompts for the MySQL password when `MYSQL_PASSWORD` is unset.
- Population experiments also require the reviewed `HS_LOCAL_PLAN` and the exact frozen World Bank input at `runs/local/SP.POP.TOTL.zip`. See [population.py](../heterosync/population.py) for the source URL, checksum and release constraints. A current download need not match that snapshot.
- The historical report workflow also reads `runs/local/lab/matrix.json`, `runs/local/benchmark/`, `smoke.json` and `live.json` under the local run directory. These private inputs are not bundled. The standalone lab and console do not depend on this harness.
