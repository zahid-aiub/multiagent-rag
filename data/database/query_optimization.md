# SQL Query Optimization

## Measure Before Optimizing

Never guess which query is slow. In PostgreSQL, enable the `pg_stat_statements` extension to find queries with the highest total execution time or mean latency, then inspect individual queries with `EXPLAIN (ANALYZE, BUFFERS)`.

```sql
SELECT query, calls, round(total_exec_time::numeric, 1) AS total_ms,
       round(mean_exec_time::numeric, 2) AS mean_ms
FROM pg_stat_statements
ORDER BY total_exec_time DESC
LIMIT 10;
```

## Fixing the N+1 Query Problem

An N+1 problem happens when code loads N parent rows (1 query) and then executes 1 additional query per parent to load child rows (N queries).

- **SQL fix:** Use a `JOIN` or `WHERE parent_id = ANY($1)` batch query.
- **Spring Data JPA / Hibernate fix:** Use `JOIN FETCH` in JPQL or `@EntityGraph(attributePaths = {"items"})` on the repository method instead of lazy-loading associations inside a loop.

## Avoid `SELECT *`

Select only the columns you need. `SELECT *` prevents Index Only Scans, increases network I/O, wastes memory on large text/JSONB columns, and breaks consumers when columns change.

## Keyset (Cursor) Pagination vs `OFFSET`

Deep `OFFSET` pagination (`LIMIT 20 OFFSET 100000`) forces the database to scan and discard 100,000 rows on every page. Use keyset pagination instead for O(log N) performance at any depth:

```sql
-- Slow for large offsets:
SELECT id, created_at FROM events ORDER BY created_at DESC, id DESC LIMIT 20 OFFSET 100000;

-- Fast keyset pagination using a composite index on (created_at DESC, id DESC):
SELECT id, created_at
FROM events
WHERE (created_at, id) < ($1, $2)
ORDER BY created_at DESC, id DESC
LIMIT 20;
```

## Write Sargable Predicates

A predicate is **sargable** (Search ARGument ABLE) when the planner can use an index on the column. Wrapping an indexed column in a function disables standard B-tree lookups:

```sql
-- Non-sargable (Seq Scan):
SELECT * FROM orders WHERE date_trunc('day', created_at) = '2026-01-15';

-- Sargable (Index Scan on created_at):
SELECT id, total_cents FROM orders
WHERE created_at >= '2026-01-15 00:00:00Z'
  AND created_at <  '2026-01-16 00:00:00Z';
```

## Batching, Statistics, VACUUM, and Connection Pooling

- **Batch writes:** Group bulk inserts into multi-row `INSERT INTO ... VALUES (...), (...)` or `COPY` rather than one round-trip per row.
- **Planner statistics:** Run `ANALYZE table_name` after large bulk loads so the query planner has accurate row-count and histogram estimates.
- **Autovacuum:** Keeps dead MVCC tuples under control and updates the visibility map for Index Only Scans. Do not disable autovacuum.
- **Connection pooling:** Each PostgreSQL backend process consumes several MB of RAM. Use an application pool (HikariCP, default `maximum-pool-size: 10`) and, at high microservice fan-out, a server-side pooler like **PgBouncer** in `transaction` pooling mode.
