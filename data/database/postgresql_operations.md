# PostgreSQL Operations Handbook

## Roles and Least Privilege

Never run applications as the `postgres` superuser. Create a dedicated login role with only the privileges it needs:

```sql
CREATE ROLE app_user LOGIN PASSWORD 'use-env-managed-secret';
GRANT CONNECT ON DATABASE orders TO app_user;
GRANT USAGE ON SCHEMA public TO app_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO app_user;
```

## Backups and Point-in-Time Recovery (PITR)

- **Logical backup (single database):** Use custom format (`-Fc`) for compression and selective parallel restore:
  ```bash
  pg_dump -Fc -U postgres -d orders -f orders_2026-12-22.dump
  pg_restore -U postgres -d orders_restored -j 4 orders_2026-12-22.dump
  ```
- **Cluster-wide roles and globals:** `pg_dumpall --globals-only > globals.sql`.
- **Point-in-Time Recovery (PITR):** Combine physical base backups (`pg_basebackup`) with continuous WAL archiving (`archive_mode = on`, or tools like `pgBackRest` / `WAL-G`) to restore to any exact timestamp before an accidental drop or corruption.

## Schema Migrations

Manage all DDL changes in version control using a migration tool:

- **Flyway:** Versioned SQL files following `V<version>__<description>.sql` (note the **double underscore**), e.g. `V1__create_orders_table.sql`, `V2__add_orders_customer_index.sql`. Flyway tracks applied scripts in `flyway_schema_history`.
- **Liquibase:** Supports SQL, YAML, XML, and JSON changesets with rollback blocks and precondition checks.

## Monitoring Active Queries

Inspect active sessions and long-running queries via `pg_stat_activity`:

```sql
SELECT pid, usename, state, now() - query_start AS duration, wait_event_type, left(query, 80)
FROM pg_stat_activity
WHERE state <> 'idle'
ORDER BY duration DESC;
```

Cancel a runaway query safely with `SELECT pg_cancel_backend(<pid>);`, or force-close the connection if it does not respond with `SELECT pg_terminate_backend(<pid>);`.

## Dangerous Commands and Safe Practices

Commands that cause immediate, irreversible data loss require extreme care:

- `DROP TABLE orders;` — permanently removes the table, its data, and its indexes.
- `TRUNCATE TABLE orders;` — immediately empties all rows and acquires an `ACCESS EXCLUSIVE` lock.
- `DELETE FROM orders;` (without a `WHERE` clause) — deletes every row in the table.

**Safe practices:** Always take a verified backup first, test destructive statements in staging, wrap ad-hoc `DELETE`/`UPDATE` in an explicit `BEGIN; ... -- verify row count ... COMMIT;` (or `ROLLBACK;`), and run `SELECT count(*)` with the exact same `WHERE` clause before executing a `DELETE`.
