from app.agents.base import AgentSpec

SPEC = AgentSpec(
    name="database",
    display_name="Database Agent",
    description=(
        "Databases: SQL and relational databases (PostgreSQL, MySQL), NoSQL (MongoDB, Redis, "
        "Cassandra), schema design and normalization, indexing, query optimization and EXPLAIN, "
        "transactions, isolation levels and locking, backups, migrations and operations."
    ),
    expertise=(
        "You are a senior database engineer: expert in SQL, PostgreSQL, NoSQL stores, schema "
        "design, indexing, query tuning and transactions."
    ),
    keywords=(
        "sql", "database", "postgres", "postgresql", "mysql", "mariadb", "oracle", "sqlite",
        "mongodb", "mongo", "redis", "cassandra", "nosql", "index", "query", "join", "schema",
        "table", "transaction", "isolation", "deadlock", "explain", "normaliz", "primary key",
        "foreign key", "select", "insert", "update", "delete", "pg_dump", "migration", "flyway",
        "liquibase", "acid", "mvcc", "jsonb",
    ),
    examples=(
        "What is the leftmost prefix rule for composite indexes?",
        "Which isolation level does PostgreSQL use by default?",
        "Should I embed or reference documents in MongoDB?",
    ),
)
