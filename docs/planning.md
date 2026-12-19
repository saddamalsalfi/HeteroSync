# Discovery and planning

Run from a directory reserved for private work. The [reference seed](../heterosync/reference/README.md) has no discovery history. Create a private catalog with `python -m heterosync init`. This command refuses to overwrite an existing file.

## Discovery

```sh
python examples/demo.py
python -m heterosync.metadata status
python -m heterosync.metadata scan sqlite university --file /path/to/university.sqlite
python -m heterosync.metadata report 1 runs/review.json
```

The example creates its own temporary catalog and illustrates an added column. The scan command is separate: replace the file path and run ID with your actual input and output. Review the report for missing sections and permissions before `python -m heterosync.metadata approve 1 --reviewer analyst`. Use `reject` for an unsuitable snapshot.

SQL Server 2022 and MySQL 8.4 discovery use [read-only query bundles](../heterosync/sql/discovery). Provide `HS_HOST`, `HS_PORT`, `HS_DATABASE`, `HS_USER`, `HS_PASSWORD` and for MySQL `HS_CA` separately per connection. See [Arabic setup](discovery.ar.md). Metadata reports may expose private schema names even though discovery requests no business rows.

## Compatibility planning

```sh
python examples/plan_demo.py
python -m heterosync.plan analyze 1 2 --schema dbo
python -m heterosync.plan export 1 runs/plan.json
python -m heterosync.coverage
```

The first command is self-contained. The next two require an approved SQL Server and MySQL snapshot pair in your private catalog. Replace their IDs and the resulting plan ID. Both CLIs accept `--catalog PATH` before the subcommand. The planner is advisory. It does not migrate schemas or start CDC. See the [Arabic planner guide](planner.ar.md) and [historical benchmark](measurements.ar.md).

Use `python -m heterosync.benchmark benchmark-local` with a new output directory to compare full and dependency-aware analysis on synthetic changes. Measurements exclude network acquisition and plan storage.
