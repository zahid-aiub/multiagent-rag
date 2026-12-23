# Database Indexing Guide

Indexes speed up reads by avoiding full table scans, at the cost of extra disk space and write overhead on `INSERT`, `UPDATE`, and `DELETE`.

## B-Tree Indexes (Default)

B-tree is the default index type in PostgreSQL and MySQL. It supports equality (`=`), range queries (`<`, `<=`, `>`, `>=`, `BETWEEN`), `IN`, `IS NULL`, `ORDER BY`, and prefix `LIKE 'abc%'`.

## Composite Indexes and the Leftmost Prefix Rule

A composite B-tree index on `(tenant_id, status, created_at)` is ordered first by `tenant_id`, then `status`, then `created_at`.

- **Can use the index:** `WHERE tenant_id = 5`, `WHERE tenant_id = 5 AND status = 'OPEN'`, and `WHERE tenant_id = 5 AND status = 'OPEN' ORDER BY created_at DESC`.
- **Cannot efficiently use the index:** `WHERE status = 'OPEN'` or `WHERE created_at > now() - interval '1 day'` without `tenant_id`.

Place equality columns before range columns (`=` before `>`/`BETWEEN`), and put high-selectivity or most frequently filtered leading columns first.

## Covering Indexes (`INCLUDE`)

A covering index includes extra non-key columns in leaf pages so PostgreSQL can satisfy the query with an **Index Only Scan** without visiting the heap table:

```sql
CREATE INDEX idx_orders_customer_cover
  ON orders (customer_id, created_at DESC)
  INCLUDE (total_cents, status);
```

## Partial and Expression Indexes

- **Partial index:** Indexes only rows matching a `WHERE` predicate—smaller, faster, and lower write cost:
  ```sql
  CREATE INDEX idx_jobs_pending ON jobs (scheduled_at) WHERE status = 'PENDING';
  ```
- **Expression index:** Indexes a computed value so queries using that expression can use the index:
  ```sql
  CREATE INDEX idx_users_lower_email ON users (lower(email));
  ```

## Specialized Index Types in PostgreSQL

- **GIN (Generalized Inverted Index):** Best for `jsonb` containment (`@>`), arrays, and full-text search (`tsvector`). Slower to update than B-tree.
- **BRIN (Block Range Index):** Stores min/max values per range of physical pages. Tiny footprint; ideal for massive append-only time-series tables correlated with physical storage order (e.g., `created_at` on event logs).

## Reading `EXPLAIN ANALYZE`

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT id, total_cents FROM orders WHERE customer_id = 42 ORDER BY created_at DESC LIMIT 20;
```

- **Seq Scan:** Reads the entire table. Optimal for small tables or when returning a large fraction of rows (>10–20%).
- **Index Scan:** Walks the index and fetches matching rows from the heap.
- **Index Only Scan:** Satisfies the query directly from the index (requires visibility map to be up to date via `VACUUM`).
- **Bitmap Heap Scan:** Collects matching page locations from one or more indexes into a bitmap, then reads heap pages sequentially; common for medium selectivity or combining two indexes.

## Safe Online Index Creation

Standard `CREATE INDEX` acquires a `SHARE` lock that blocks writes (`INSERT`/`UPDATE`/`DELETE`) for the entire build. In production PostgreSQL, always use `CONCURRENTLY`:

```sql
CREATE INDEX CONCURRENTLY idx_orders_created_at ON orders (created_at);
```

`CREATE INDEX CONCURRENTLY` cannot run inside a transaction block and takes longer (two table scans), but allows concurrent reads and writes. If it fails, it leaves an `INVALID` index that you should drop with `DROP INDEX CONCURRENTLY`.
