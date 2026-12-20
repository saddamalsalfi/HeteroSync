# Runtime catalog

This package owns the reference seed `catalog.sqlite` (schema revision **0.4**). Its 1,238 engine entries are directory records. Only four connector definitions and three directional routes are implemented. MySQL 8.0.43 is a connector template, not a relabeling of the 8.4 type inventory.

- `connectors.json` defines generic setup examples. It contains no credentials or machine identity. The seed records its digest and the connector policy in `source_registry`.
- `words.json` and `encodings.json` are fixed reference inputs. See [notices](../../NOTICE.md).
- The console opens this seed read-only. Use `python -m heterosync init` for a private discovery catalog under `runs/`. A separate [checksum manifest](../../SHA256SUMS) protects against accidental edits.
- [UDMSR](https://github.com/saddamalsalfi/UDMSR) supplies the preferred directory and semantic review rules via a [verified cache](../../docs/UDMSR.md). The [manifest](udmsr.json) pins the approved snapshot and both source archives. Do not replace this policy seed with a UDMSR database.
