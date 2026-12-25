"""MySQL access helpers: engine factory, SQL script runner and bulk insert."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

from olist_analytics.config import DatabaseSettings, Layer, Settings, validate_identifier

# Rows per executemany() call. PyMySQL rewrites each batch into one
# multi-row INSERT, which keeps memory bounded and round trips low.
INSERT_BATCH_SIZE = 5_000

# Limits in seconds. A remote server can vanish without closing the connection, and
# the driver would then wait forever. TiDB Cloud drops a connection after 340 silent
# seconds and recommends replacing connections after five minutes.
CONNECT_LIMIT = 10
ANSWER_LIMIT = 300
CONNECTION_AGE_LIMIT = 300

_PLACEHOLDER_RE = re.compile(r"\{\{(raw|staging|warehouse)\}\}")

# Errors that mean "this account may not do that": schema, table and column
# access denied (MySQL and TiDB), and TiDB's own "privilege check fail" (8121).
ACCESS_DENIED_CODES = frozenset({1044, 1142, 1143, 8121})
# Unknown database, no such table (or view).
NOT_FOUND_CODES = frozenset({1049, 1146})


def error_code(exc: DBAPIError) -> int | None:
    """The server's error number behind a SQLAlchemy exception, if there is one."""
    return exc.orig.args[0] if exc.orig is not None and exc.orig.args else None


def is_access_denied(exc: DBAPIError) -> bool:
    """True if the server refused the statement for lack of privileges."""
    return error_code(exc) in ACCESS_DENIED_CODES


def is_not_found(exc: DBAPIError) -> bool:
    """True if the statement named a schema, table or view that does not exist."""
    return error_code(exc) in NOT_FOUND_CODES


def make_engine(settings: Settings, layer: Layer | None = None, echo: bool = False) -> Engine:
    """Create an engine; optionally with a layer's schema as the default database.

    The only place that connects to a database. For a remote server the certificate
    check is mandatory (see :meth:`DatabaseSettings.tls_context`) and silence has a
    limit. A server on this computer may take as long as it needs.
    ``pool_pre_ping`` keeps long sessions resilient to MySQL's idle timeout.
    SQLAlchemy masks the password in the engine's string form.
    """
    schema = settings.db.schema_for(layer) if layer else None
    options: dict[str, Any] = {}
    if (tls := settings.db.tls_context()) is not None:
        options["ssl"] = tls
    if settings.db.is_remote:
        options["connect_timeout"] = CONNECT_LIMIT
        options["read_timeout"] = options["write_timeout"] = ANSWER_LIMIT
    return create_engine(
        settings.db.url(schema),
        connect_args=options,
        pool_pre_ping=True,
        pool_recycle=CONNECTION_AGE_LIMIT,
        echo=echo,
    )


def quote_identifier(name: str) -> str:
    """Back-quote a validated MySQL identifier."""
    return f"`{validate_identifier(name, 'identifier')}`"


def render_sql(sql: str, db: DatabaseSettings) -> str:
    """Replace ``{{raw}}``, ``{{staging}}`` and ``{{warehouse}}`` with schema names.

    Schema names are validated identifiers, so the substitution cannot inject
    SQL. Any other ``{{...}}`` token is left untouched and will fail loudly in
    MySQL.
    """
    names = {
        "raw": db.raw_schema,
        "staging": db.staging_schema,
        "warehouse": db.warehouse_schema,
    }
    return _PLACEHOLDER_RE.sub(lambda m: quote_identifier(names[m.group(1)]), sql)


def split_sql_statements(sql: str) -> list[str]:
    """Split a script into statements on ``;`` at the end of a line.

    Project scripts never contain semicolons inside string literals or stored
    procedures, which keeps this deliberately simple. ``--`` comment lines are
    dropped.
    """
    statements: list[str] = []
    current: list[str] = []
    for line in sql.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        current.append(line)
        if stripped.endswith(";"):
            statement = "\n".join(current).strip().rstrip(";").strip()
            if statement:
                statements.append(statement)
            current = []
    tail = "\n".join(current).strip()
    if tail:
        statements.append(tail)
    return statements


def run_sql_file(conn: Connection, path: Path, db: DatabaseSettings) -> int:
    """Execute every statement in ``path``; return the number executed."""
    statements = split_sql_statements(render_sql(path.read_text(encoding="utf-8"), db))
    for statement in statements:
        # Statements contain no bind parameters; escape ':' so SQLAlchemy's
        # text() does not treat literals such as '00:00:00' as parameters.
        conn.execute(text(statement.replace(":", r"\:")))
    return len(statements)


def _batches(rows: Iterable[Sequence[Any]], size: int) -> Iterator[list[Sequence[Any]]]:
    batch: list[Sequence[Any]] = []
    for row in rows:
        batch.append(row)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def bulk_insert(
    conn: Connection,
    table: str,
    columns: Sequence[str],
    rows: Iterable[Sequence[Any]],
    batch_size: int = INSERT_BATCH_SIZE,
) -> int:
    """Insert ``rows`` into ``table`` (``schema.table`` allowed); return rows inserted.

    Uses the DB-API cursor directly for speed. Values are always sent as bound
    parameters, never interpolated into SQL.
    """
    target = ".".join(quote_identifier(part) for part in table.split("."))
    column_sql = ", ".join(quote_identifier(c) for c in columns)
    placeholders = ", ".join(["%s"] * len(columns))
    statement = f"INSERT INTO {target} ({column_sql}) VALUES ({placeholders})"  # noqa: S608
    dbapi_conn = conn.connection.dbapi_connection
    assert dbapi_conn is not None  # noqa: S101 - narrowing for mypy
    cursor = dbapi_conn.cursor()
    total = 0
    try:
        for batch in _batches(rows, batch_size):
            cursor.executemany(statement, batch)
            total += len(batch)
    finally:
        cursor.close()
    return total
