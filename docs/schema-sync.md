# Selected table snapshots and keyed refresh

Choose **Inspect & continue** for this specialized workflow, not [Universal preview](universal.md). This path is independent of the two-table CDC and SQLite contracts. It supports SQL Server 2022 → MySQL 8.0.43 or 8.4 in the [console](console.md). It is **not** a continuous change feed.

## Review first

1. Use a dedicated, existing, empty MySQL database. Inspect one pair at a time. The source needs metadata visibility (`VIEW DEFINITION`); copying also requires `SELECT`. The destination account must see the whole schema, dependencies and triggers. Use a dedicated target without external dependencies and permissions for the selected operations (including staging, indexes, constraints, rename and cleanup).
2. **Inspect & continue** reads catalog metadata, partition estimates and optional cached function counters. No source rows, DDL, CDC configuration or gate events are involved in this step. The table list starts unchecked. Selecting a child includes its ancestors; removing a parent removes its dependents. Review the **DDL** for each selected table. The SQL shown uses the final names; execution substitutes private staging names.
3. Check the UDMSR version, exact rule candidates and conversion risks. A missing rule is not an approval. Mappings use a local allowlist; text from the reference is never executed. Unsupported features block the affected selection. Back up any important data. Provision space for staging, indexes and verification.
4. Pause external writers and schema changes on both sides **for the entire operation**. Use **Review creation & copy**, check the list and enter the destination name to approve. A single-use, 30-minute inspection ticket binds the profile and plan. The worker locks the destination for cooperating consoles and recomputes the plan. The operator, not the advisory lock, must keep the source stable.
5. Reinspect after every job. **Compare** checks rows without changes. **Review refresh** reads the entire managed selection and issues inserts, updates and deletes by primary key; it does not read CDC or merge independent writes. The managed set is fixed. To change it, select a new empty destination.

## Computed columns

The console inspects SQL Server metadata for runtime versus persisted computed columns. Review **DDL** for the functions, views and source tables visible through dependency metadata. This is advisory: dynamic SQL, indirect references, cross-database modules, encrypted modules and limited catalog visibility can hide dependencies. A table used in a computation is not automatically an extra replication target. SQL Server evaluates the expression; the replica stores the resulting value, not the expression.

### Adaptive computation

Under **Advanced settings → Computed columns during transfer**, choose **Adaptive** (default) or **Native functions only**. Inspect again after changing modes. Neither setting writes to SQL Server. The DDL panel lists direct per-column functions, optional average CPU and logical reads from the database plan cache, estimated scheduling weight and any index suggestion. Cache averages describe past calls, not this job. No server-wide permissions are required for the optimization. No DDL is issued for these suggestions.

- Preview recognizes a closed set of SQL shapes. **Running balances:** a non-persisted, three-integer-argument scalar function computes a non-negative difference of two MONEY sums by account and period, ordered by an integer primary key, with a posted flag and a simple header/detail join. Recognition checks the column expression, module bodies, dependencies, projected view names, base types and unique keys. It does not depend on application object names. Unrecognized columns use their native projection. Definition text stays in memory and is not executed as input SQL.
- **Pre-aggregation:** for compatible non-persisted functions of one integer key, the reader can share a positive-only average and two conditional counts (at/above or below a per-row threshold). It validates the entire function, branch selectors, shared eligibility flag, input types and dependency chain through simple views. The SQL uses the original view, including its joins and duplicate rows. One grouped result is left-joined to the driving table; absent groups and NULL averages return zero only for functions that specify that policy. The average's positive-only predicate does not filter the counts. Unrelated expressions remain native.
- For REAL averages, a read-only guard checks the range and number of positive inputs in each group. More than 65,536 values or a ratio above 1,024 in any group keeps the table on the native path to avoid order-sensitive rounding. The guard runs separately so the fast query never evaluates the original average inside a CASE expression. An account must have SELECT access to the source view; a failed probe uses native evaluation.
- On approved bootstrap, resume or refresh, before any staging writes, up to nine **actual** keys spread over the table are compared against native SQL results. A mismatched value (including NULL), missing key, empty sample or failed probe keeps the table on native evaluation. A successful probe enables the recognized projection for copy and recovery. A single work unit protects window boundaries and avoids repeating the full aggregation for every worker. Other tables can still run in parallel. A running balance retains missing parents and unposted rows, but only eligible entries contribute to the sums.
- A sample is **not** proof of equivalence for every row. For an independent, complete native check before publication select **Fresh source read**. It can be as slow as the original evaluation. Standalone **Compare** always uses native source expressions. **Captured values** validates destination readback against the projected values, not against a second native computation.
- Suggestions such as an account/order key are for DBA review on an isolated copy. They are omitted if the leading keys already exist. Index changes can invalidate a prior plan; do not alter a live source during transfer.

### Verification

For expensive native runtime columns the scheduler considers ranges at 512–4,096 estimated rows, not 25,000. It still requires a single integer primary key. A native fetch starts with at most 8 rows and continues in blocks of at most 64, respecting lower configured limits. Large or skewed keys, locks and expensive per-row calculations can still delay a fetch. The preflight panel reports rows returned to the client, not server-internal work. An elapsed timer is not a timeout.

Choose **Advanced settings → Computed value verification**:

- **Captured values** (console default): while reading a table with runtime expressions, retain the count and a SHA-256 fingerprint per range, not raw records. Re-read the actual MySQL rows after transfer and compare them against those fingerprints before publication or commit. Integer-key streams are ordered by key. Other keys use sorted fixed-length row digests in a temporary SQLite database, including duplicate occurrences. A mismatch fails the job. Fingerprints are scoped to this operation, never written to profiles or reused on restart.
- **Fresh source read**: evaluate the source again during verification. This is also the compatibility behavior for API requests that omit the setting. Choose it if verification must include a new source evaluation. Volatile expressions may produce different values even when writers are paused.
- **Compare** always reads both sides afresh. Tables without runtime expressions retain their existing verification path. Pausing external writers on both sides, including upstream inputs of functions, is required for the entire job. Captured verification protects the transfer; it does not detect changes made after the source read or provide a database-wide point-in-time snapshot.

An empty stage contains no prior row values to compare. The worker still verifies its definition, tests actual emptiness (not estimates), and checks again before dispatch. The source projection is deferred to the normal copy phase and every published table is verified. A partially populated stage still needs a second source pass to find missing occurrences. Do not drop stage tables, disable constraints, replace user-defined functions or change source indexes automatically. Review expensive joins and index coverage with the database owner outside active jobs.

## Verify and resume

Names of the form `_hs_stage_<batch>_<source object ID>` are private copies, not final names. They can remain after a failed or interrupted copy, relationship installation or verification. **Do not drop or manually rename them.** A full table count is not evidence of a published snapshot or complete rows.

1. Back up the target, pause writers and schema changes on both sides and use **Inspect & continue** for the same pair. Preview reads metadata only. Search by source, final or staging name. The plan separates installed keys from pending ones. An untrusted SQL Server key is a request for validation, not proof of an orphan.
2. **Verify & resume** appears only for one recognized InnoDB group with a matching prior run and plan. Review the locked selection, confirm the pause and enter the target name. Mixed batches, unrelated objects, triggers, a competing owner or unexpected references block recovery. With any keys installed, the exact batch prefix and complete, explicitly approved table IDs are mandatory. Without keys, legacy records lacking IDs can qualify only for a full selection.
3. Under the target lock the owner recomputes the plan. The worker checks each definition against a session-private reconstruction (requires CREATE TEMPORARY TABLES). Only verified FK clauses and matching generated supporting indexes are normalized for comparison. Child and parent schemas, names, ordered columns and actions must match. It then checks retained rows against the source, including duplicate multiplicity.
4. **Before the first key:** empty or absent tables follow the copy path. Only missing row occurrences are inserted into partial tables, after preflight. Extra or conflicting rows halt recovery. **With any key installed:** all selected tables, including empty ones, must already match in full. Missing or conflicting rows stop the run with no data repair. Existing tables and constraints are not dropped.
5. Existing relationships are checked for orphan rows. The engine adds only missing keys, verifies the complete relationship inventory and compares every table before publishing all final names and the marker together. If a staged manifest is left by an interrupted publication, a group is mixed or a definition differs, preserve the objects for manual review. There is no automatic resume.

### Foreign key installation

Missing keys on one child share one ALTER. Up to the worker limit, independent groups can run concurrently; tables sharing a parent or another endpoint wait for one another. The console shows active tables, completed statements and verified keys. A stop waits for in-flight statements. The job keeps the copied tables from the start of this phase, including constraints already applied. The next inspection uses actual server metadata, not the last displayed counter.

Dedicated MySQL DDL sessions retain the configured TLS policy and enabled FK checks, with a 30-minute read timeout. Only confirmed lock timeouts or deadlocks are retried (three attempts total). A disconnected ALTER has an unknown outcome: wait for the server to finish, then reinspect. A connection failure does not justify replaying a statement blindly or disabling constraints.

### Conditional lookup projections

In Adaptive mode a non-persisted scalar column can qualify for a set-based read.
The recognizer checks the complete function body and catalog dependencies, not application object names.
It supports direct calls with an INT primary key, a constant SMALLINT discriminator and a constant BIT mode,
two conditional INNER JOIN lookups with an optional zero filter, and matching plain monetary,
integer or compatible VARCHAR return values. Columns sharing the same lookup are grouped per reference.
Unrelated columns still use the native projection. A missing match remains NULL. A repeated header
value is eligible only if it comes from the same header key. At most one detail may qualify per detail result.

At approved execution the engine checks the code pages, all relevant join cardinalities and up to
nine distributed keys against the original functions. An ambiguous result, a failed probe or an empty
sample keeps native evaluation. The actual grouped read checks cardinality again and stops on drift.
No index, view or function is created in the source. A fresh parity read still uses native expressions.
Snapshot mode retains its existing evidence checks; neither mode skips target verification.

For constrained-stage recovery, a still-expensive native computed table with a single integer key
and multiple planned ranges can be checked in parallel up to the configured worker limit.
Every range must match. The owner retains only counts and range evidence for final verification,
not source values. Whole-table projections never split; keyless and row-repair cases keep their existing path.
Keep writers paused throughout the run, as the workers read independent sessions.

### Interrupted readers

A lost MySQL connection or ODBC timeout fails the current check. The console retains the preflight table number and last read count, not row values or query text. These counters are diagnostic only. Wait for the previous run to end, restore connectivity and inspect the original pair again. Never use the counter as a resume offset. Readers are closed before their sessions, and a broken session is not reused for further queries.

## Parallel snapshots and comparison

Under **Advanced settings**, choose 1–8 copy and comparison workers. The suggested setting is 2–4 based on logical CPUs. One runs sequentially. The worker limit is part of the inspected profile, not the replica fingerprint. Inspect again after changing it. Keep external writes paused: separate connections do not share a database snapshot.

- A work unit is either a complete table or a range of a single integer primary key. Starting at 25,000 estimated rows (512–4,096 for native runtime expressions) the scheduler obtains source key extrema during approved execution. Ranges are half-open with unbounded outer edges, including negative and sparse keys. Estimates guide scheduling, never row filtering. Skewed keys can give uneven durations. Units start in descending estimated cost. The dispatcher updates the priorities of pending ranges using observed completion times, without moving boundaries or interrupting running tasks.
- Each spawned process opens a private connection per server using the same connector and TLS rules. Budget for the coordinator plus up to one pair per worker. Workers check the server and database binding before they read or write. Only job inputs and counters cross process boundaries, never the rows being transferred. Higher concurrency can increase memory, log and disk pressure. Reduce the limit if needed.
- Workers commit only to private staging tables. The owner waits for all to exit before installing foreign keys, verification and publication. During copy, cancellation stops dispatch. After workers exit, cleanup is limited to new objects from the current attempt. Once relationship work starts, completed stages are retained. No automatic resume. Never restart a running job just to change this setting.
- Single integer keys use an ordered merge. SQL Server streams source rows; MySQL supplies bounded pages by strict key seek. A page is fully buffered and its cursor closed before waiting for any more source work, including computed columns. This prevents a slow source from stalling a large unread MySQL response. Counts include unmatched rows outside the source key range. Composite, non-integer and keyless tables use the duplicate-aware digest comparison. Refresh (including its verification) stays on one connection for session-local temporary tables and transactional visibility. CDC and SQLite are unchanged.
- The dashboard shows work units, tables, estimated rows, active workers and average rows/second for the current phase. It distinguishes functions observed on job-owned worker sessions from possible functions inferred from catalog metadata. Live sampling is optional and may miss short calls. The rolling speed uses up to 15 seconds of returned rows, not cumulative speed. Estimated remaining time applies only to the current phase (current table in preflight/repair), excludes retained rows and disappears on stalls or insufficient data. It is not a whole-job forecast. Scanned rows advance by batch; final verified totals still come from completed work units.

## Mapping and execution boundaries

- Table names use the original name for dbo, otherwise schema__name; case follows target settings. Review collisions, identifier limits, row widths and index lengths. Keys and ordinary indexes preserve column order, but not SQL Server clustering or included columns. Filtered and disabled indexes, hidden/masked/encrypted columns, row filters, unsupported types and incompatible foreign keys require manual review.
- Integer ranges, binary data, fixed point, Unicode text and temporal representations are explicit. Date, time, datetime2 and datetimeoffset use ISO text to retain precision and range. SQL Server datetime uses DATETIME(3). Fixed strings become variable strings. utf8mb4 binary comparison is not the original collation; sort order, key equality, padding and NULL uniqueness may differ. Wide fields may become long text or blobs. Identity, computed values and rowversion become ordinary data. No defaults, CHECK expressions, procedures, triggers, permissions, views or jobs are cloned.
- The initial load builds InnoDB staging tables, inserts in batches of at most 1,000 rows, and adds foreign keys after loading. Even untrusted source keys are enforced. Type, key, FK or comparison failures stop publication. No automatic weakening of constraints or truncation is attempted. After verification, one multi-table rename publishes the selection and `_hs_replica_v1` (source binding and per-table schema fingerprints). Do not edit this marker. It is a consistency check, not an access-control boundary.
- The non-integer/composite/keyless comparison path counts SHA-256 row and key digests using a disk-backed temporary SQLite store to distinguish duplicates, missing, extra and changed rows. This checks converted values, **not** equivalence of database semantics. Only job summaries and counts, not row values or connection passwords, are stored in console history.
- A keyed refresh uses session-local temporary tables and commits target DML only after verification. A changed keyless table blocks refresh; compare and take a fresh snapshot in a new empty database. Cyclic dependencies and unique-value swaps can make a refresh fail even if both independent snapshots are valid. Reinspect after any connection loss. An interrupted DDL job may leave private `_hs_stage_` tables. Review them manually; the console will not adopt or erase an existing unmanaged schema.
- Large databases require capacity for the full source scan, target transactions, temporary disk, individual large fields and server packet limits. This is a research preview; validate each mapping with representative isolated data before relying on it.
