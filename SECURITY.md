# Security policy

Report suspected vulnerabilities privately through [GitHub security advisories](https://github.com/saddamalsalfi/HeteroSync/security/advisories/new) if enabled. Otherwise [contact the maintainer](https://github.com/saddamalsalfi) to establish a private channel. Do not post credentials, connection strings, profile databases, session links or customer information in public issues.

Include the commit, affected component, impact and a minimal reproduction using synthetic data. Use the latest release to reproduce an issue when practical. Report the application version and transfer route separately.

Keep the console on loopback. The session URL grants access to the local console. Stop jobs before exiting. Use verified server identities and dedicated accounts for live operation. Keep backups independent of replication. Prepared journal/CDC routes and the specialized keyed refresh can propagate deletes. Universal transfers do not delete extra rows.

- Test connections with the least privileges needed. Database creation requires a separate confirmation and a capable target account. Provision externally if the normal transfer account lacks that permission.
- Limit generic ODBC to trusted server DSNs. Verify the driver, target transaction support and certificate settings separately. Never enter a connection string in the DSN field.
- Stop external writes and schema changes during a snapshot and its verification. A failed run can leave durable checkpoints or committed DDL. Inspect the target before retrying.
- Use synthetic data and unique temporary passwords in the Docker labs. Do not publish screenshots, history exports or lab logs containing private identifiers.
