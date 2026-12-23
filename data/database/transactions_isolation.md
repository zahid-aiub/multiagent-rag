# Database Transactions and Isolation Levels

## ACID Properties

- **Atomicity:** All operations in a transaction succeed together or all roll back.
- **Consistency:** Every committed transaction leaves the database satisfying all constraints, triggers, and invariants.
- **Isolation:** Concurrent transactions do not interfere with each other beyond the guarantees of the chosen isolation level.
- **Durability:** Once committed, changes survive crashes via Write-Ahead Logging (WAL).

## Isolation Levels and Anomalies

| Isolation Level | Dirty Read | Non-Repeatable Read | Phantom Read | Serialization Anomaly (Write Skew) |
|---|---|---|---|---|
| `READ UNCOMMITTED` | Possible (in PG behaves as `READ COMMITTED`) | Possible | Possible | Possible |
| `READ COMMITTED` | Prevented | Possible | Possible | Possible |
| `REPEATABLE READ` | Prevented | Prevented | Prevented in PostgreSQL (snapshot isolation) | Possible (write skew) |
| `SERIALIZABLE` | Prevented | Prevented | Prevented | Prevented (SSI) |

### Engine Defaults

- **PostgreSQL default:** `READ COMMITTED`. Each statement sees a snapshot of data committed before that statement began.
- **MySQL InnoDB default:** `REPEATABLE READ`. A transaction sees a consistent snapshot from its first read.

## MVCC (Multi-Version Concurrency Control)

PostgreSQL implements MVCC by storing multiple row versions (tuples) tagged with transaction IDs (`xmin`, `xmax`). Readers never block writers and writers never block readers. Dead tuples left behind by `UPDATE` and `DELETE` are reclaimed later by `VACUUM` / autovacuum.

## Locking Strategies

### Pessimistic Locking (`FOR UPDATE` and `SKIP LOCKED`)

Lock selected rows until the transaction commits so no other transaction can modify them concurrently:

```sql
BEGIN;
SELECT id, balance FROM accounts WHERE id = 101 FOR UPDATE;
UPDATE accounts SET balance = balance - 500 WHERE id = 101;
COMMIT;
```

For job queues backed by PostgreSQL, use `FOR UPDATE SKIP LOCKED` so multiple workers claim distinct jobs without blocking each other:

```sql
SELECT id, payload
FROM job_queue
WHERE status = 'READY'
ORDER BY created_at
LIMIT 1
FOR UPDATE SKIP LOCKED;
```

### Optimistic Locking (Version Column)

Avoid holding database locks across user think-time by checking a `version` column on update:

```sql
UPDATE products
SET stock = stock - 1, version = version + 1
WHERE id = 77 AND version = 3;
```

If 0 rows are affected, another transaction updated the row first—retry or return HTTP 409 Conflict.

## Deadlocks and Keeping Transactions Short

A deadlock occurs when Transaction A locks row 1 and waits for row 2 while Transaction B locks row 2 and waits for row 1. PostgreSQL detects deadlocks (after `deadlock_timeout`, default 1s) and aborts one transaction with SQLSTATE `40P01`.

- **Prevention:** Always acquire locks in a consistent canonical order (e.g., sorted by primary key `id ASC`).
- **Keep transactions short:** Never make external HTTP calls, send emails, or wait on user input inside an open database transaction; long transactions hold locks, bloat MVCC dead tuples, and exhaust connection pools.
