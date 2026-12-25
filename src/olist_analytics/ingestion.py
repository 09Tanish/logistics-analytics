"""Load the original CSV files into the raw layer, with a full audit trail.

Workflow for one run:

1. **Pre-flight:** every expected file must exist and match the header
   contract; otherwise nothing is loaded.
2. **Dataset kind:** synthetic files are recognised by their SHA-256
   fingerprints (with or without the manifest; see ``dataset_identity``).
   Modified, incomplete or mixed synthetic folders are refused. Synthetic data
   is only loaded when the caller explicitly allows it (the CLI requires a
   test schema prefix), and synthetic and real loads are never mixed in one
   raw schema.
3. **Idempotency:** a file whose SHA-256 matches the latest successful load of
   that table is *skipped* (logged as ``skipped``), so re-running never
   duplicates data. A changed file is loaded as a new batch (new
   ``load_id``); earlier batches are kept, never overwritten.
4. **Atomic, insert-only load:** the ``etl_load_log`` row (status
   ``succeeded``), the data rows and the rejects are inserted in one
   transaction. On failure the transaction rolls back and a separate
   ``failed`` row records the attempt and its error. Nothing in the raw
   schema is ever updated or deleted, so the pipeline user needs only
   ``SELECT`` and ``INSERT`` there (see config/mysql/create_app_user.example.sql).
5. **Malformed records** are rejected individually (see ``csv_reader``) and
   stored in ``etl_load_rejects``. If more than ``max_reject_ratio`` of a
   file's records are rejected, the whole file is refused.

Creating or altering raw tables is an administrator task
(``olist-admin migrate``). :func:`init_raw_layer` only creates what is missing
when the connected user may, and otherwise explains what to run.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from olist_analytics.config import DatabaseSettings
from olist_analytics.csv_reader import SourceFileRead, file_facts, read_source_file
from olist_analytics.dataset_identity import DatasetIdentityError, identify_dataset
from olist_analytics.db import bulk_insert, is_access_denied, quote_identifier, run_sql_file
from olist_analytics.ddl import RAW_COLLATION, RAW_META_COLUMNS, all_raw_table_ddl
from olist_analytics.logging_utils import get_logger
from olist_analytics.schemas import ALL_TABLES, TableSchema
from olist_analytics.source_files import assert_source_dir

log = get_logger(__name__)

DEFAULT_MAX_REJECT_RATIO = 0.01


class IngestionError(RuntimeError):
    """Raised when a file cannot be ingested."""


@dataclass(frozen=True, slots=True)
class LoadResult:
    """Outcome of loading one file."""

    table: str
    file_name: str
    status: str  # succeeded | skipped | failed
    load_id: int | None
    rows_read: int
    rows_loaded: int
    rows_rejected: int
    message: str = ""


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def sql_dir(project_root: Path) -> Path:
    """Folder holding the project's SQL scripts."""
    return project_root / "sql"


def raw_layer_status(conn: Connection, db: DatabaseSettings) -> tuple[list[str], list[str]]:
    """Return ``(missing tables, raw tables with the wrong collation)``."""
    rows = conn.execute(
        text(
            "SELECT table_name, table_collation FROM information_schema.tables "
            "WHERE table_schema = :s"
        ),
        {"s": db.raw_schema},
    ).all()
    existing = {str(name): str(collation) for name, collation in rows}
    expected = ["etl_load_log", "etl_load_rejects", *(t.name for t in ALL_TABLES)]
    missing = [name for name in expected if name not in existing]
    wrong = [t.name for t in ALL_TABLES if t.name in existing and existing[t.name] != RAW_COLLATION]
    return missing, wrong


def migrate_raw_layer(engine: Engine, db: DatabaseSettings, project_root: Path) -> None:
    """Create the audit and raw tables and fix raw collations (administrator task).

    Idempotent. Raw tables created by an earlier version with a non-binary
    collation are converted in place to ``utf8mb4_bin``; the stored values are
    unchanged (same character set).
    """
    with engine.begin() as conn:
        run_sql_file(conn, sql_dir(project_root) / "raw" / "00_etl_metadata.sql", db)
        for statement in all_raw_table_ddl(db.raw_schema):
            conn.execute(text(statement))
        _, wrong = raw_layer_status(conn, db)
        for table_name in wrong:
            log.warning("Converting %s.%s to %s", db.raw_schema, table_name, RAW_COLLATION)
            conn.execute(
                text(
                    f"ALTER TABLE {quote_identifier(db.raw_schema)}."
                    f"{quote_identifier(table_name)} "
                    f"CONVERT TO CHARACTER SET utf8mb4 COLLATE {RAW_COLLATION}"
                )
            )
    log.info("Raw layer migrated in schema %s", db.raw_schema)


def init_raw_layer(engine: Engine, db: DatabaseSettings, project_root: Path) -> None:
    """Make sure the raw layer is ready; run no DDL when it already is.

    The regular pipeline user has no DDL rights on the real raw schema. If
    tables are missing or need converting and the user may not do it, this
    raises :class:`IngestionError` asking for ``olist-admin migrate``.
    """
    with engine.connect() as conn:
        missing, wrong = raw_layer_status(conn, db)
    if not missing and not wrong:
        log.info("Raw layer ready in schema %s", db.raw_schema)
        return
    try:
        migrate_raw_layer(engine, db, project_root)
    except DBAPIError as exc:
        if is_access_denied(exc):
            raise IngestionError(
                f"The raw layer in {db.raw_schema} needs an administrator "
                f"(missing tables: {missing or 'none'}; collation to convert: {wrong or 'none'}). "
                "Run `olist-admin migrate` with the administrator account "
                "(see docs/DATA_ENGINEERING.md, 'Database permissions')."
            ) from exc
        raise


def is_synthetic_dir(source_dir: Path) -> bool:
    """True if the folder holds synthetic data (by fingerprint, manifest or not).

    Raises:
        IngestionError: the folder mixes synthetic and other files, or a
            synthetic dataset is incomplete or modified.
    """
    try:
        return identify_dataset(source_dir).is_synthetic
    except DatasetIdentityError as exc:
        raise IngestionError(str(exc)) from exc


def latest_successful_loads(conn: Connection, db: DatabaseSettings) -> dict[str, int]:
    """``{table_name: load_id}`` of the most recent successful load per table."""
    log_table = f"{quote_identifier(db.raw_schema)}.etl_load_log"
    rows = conn.execute(
        text(
            f"SELECT table_name, MAX(load_id) FROM {log_table} "  # noqa: S608
            "WHERE status = 'succeeded' GROUP BY table_name"
        )
    )
    return {str(name): int(load_id) for name, load_id in rows}


def _dataset_kinds(conn: Connection, db: DatabaseSettings) -> set[bool]:
    log_table = f"{quote_identifier(db.raw_schema)}.etl_load_log"
    rows = conn.execute(
        text(f"SELECT DISTINCT is_synthetic FROM {log_table} WHERE status = 'succeeded'")  # noqa: S608
    )
    return {bool(row[0]) for row in rows}


def _latest_sha(conn: Connection, db: DatabaseSettings, table: str) -> str | None:
    log_table = f"{quote_identifier(db.raw_schema)}.etl_load_log"
    row = conn.execute(
        text(
            f"SELECT file_sha256 FROM {log_table} "  # noqa: S608
            "WHERE table_name = :t AND status = 'succeeded' ORDER BY load_id DESC LIMIT 1"
        ),
        {"t": table},
    ).first()
    return str(row[0]) if row else None


def _insert_log(
    conn: Connection,
    db: DatabaseSettings,
    table: TableSchema,
    sha256: str,
    size: int,
    is_synthetic: bool,
    status: str,
    started: datetime,
    read: SourceFileRead | None = None,
    loaded: int = 0,
    message: str | None = None,
) -> int:
    """Insert one complete, final ``etl_load_log`` row (rows are never updated)."""
    log_table = f"{quote_identifier(db.raw_schema)}.etl_load_log"
    result = conn.execute(
        text(
            f"INSERT INTO {log_table} (table_name, file_name, file_sha256, file_size_bytes, "  # noqa: S608
            "is_synthetic, rows_read, rows_loaded, rows_rejected, status, message, "
            "started_at_utc, finished_at_utc) "
            "VALUES (:t, :f, :sha, :size, :syn, :read, :loaded, :rejected, :status, :msg, "
            ":start, :finish)"
        ),
        {
            "t": table.name,
            "f": table.file_name,
            "sha": sha256,
            "size": size,
            "syn": int(is_synthetic),
            "read": read.records_read if read else 0,
            "loaded": loaded,
            "rejected": len(read.rejects) if read else 0,
            "status": status,
            "msg": (message or "")[:1000] or None,
            "start": started,
            "finish": _utcnow(),
        },
    )
    load_id = result.lastrowid
    if load_id is None:  # pragma: no cover - MySQL always returns it
        raise IngestionError("MySQL did not return a load_id")
    return int(load_id)


def _insert_rejects(
    conn: Connection, db: DatabaseSettings, load_id: int, read: SourceFileRead
) -> None:
    if not read.rejects:
        return
    bulk_insert(
        conn,
        f"{db.raw_schema}.etl_load_rejects",
        ("load_id", "record_number", "line_number", "reason", "raw_text"),
        (
            (load_id, r.record_number, r.line_number, r.reason[:500], r.raw_text)
            for r in read.rejects
        ),
    )


def ingest_file(
    engine: Engine,
    db: DatabaseSettings,
    path: Path,
    table: TableSchema,
    is_synthetic: bool,
    max_reject_ratio: float = DEFAULT_MAX_REJECT_RATIO,
) -> LoadResult:
    """Load one file into its raw table (see module docstring for the rules)."""
    started = _utcnow()
    facts = file_facts(path)
    with engine.begin() as conn:
        if _latest_sha(conn, db, table.name) == facts.sha256:
            load_id = _insert_log(
                conn,
                db,
                table,
                facts.sha256,
                facts.size_bytes,
                is_synthetic,
                "skipped",
                started,
                message="identical file already loaded",
            )
            log.info("%-22s skipped (identical file already loaded)", table.name)
            return LoadResult(table.name, table.file_name, "skipped", load_id, 0, 0, 0)

    read = read_source_file(path, table)
    sha, size = read.facts.sha256, read.facts.size_bytes
    reject_ratio = len(read.rejects) / read.records_read if read.records_read else 0.0
    if reject_ratio > max_reject_ratio:
        message = (
            f"{table.file_name}: {len(read.rejects)} of {read.records_read} records "
            f"rejected ({reject_ratio:.2%}), above the limit of {max_reject_ratio:.2%}."
        )
        with engine.begin() as conn:
            load_id = _insert_log(
                conn, db, table, sha, size, is_synthetic, "failed", started, read, 0,
                f"IngestionError: {message}",
            )  # fmt: skip
            _insert_rejects(conn, db, load_id, read)  # keep evidence of what was rejected
        log.error("%-22s FAILED (load_id=%s): %s", table.name, load_id, message)
        raise IngestionError(
            f"{message} See {db.raw_schema}.etl_load_rejects for load_id {load_id}."
        )

    try:
        with engine.begin() as conn:
            load_id = _insert_log(
                conn, db, table, sha, size, is_synthetic, "succeeded", started, read,
                len(read.records),
            )  # fmt: skip
            loaded = bulk_insert(
                conn,
                f"{db.raw_schema}.{table.name}",
                (*RAW_META_COLUMNS, *table.column_names),
                (
                    (load_id, number, *values)
                    for number, values in zip(read.record_numbers, read.records, strict=True)
                ),
            )
            if loaded != len(read.records):  # pragma: no cover - defensive
                raise IngestionError(f"inserted {loaded} of {len(read.records)} rows")
            _insert_rejects(conn, db, load_id, read)
    except Exception as exc:
        # The transaction rolled back: record the failed attempt on its own.
        with engine.begin() as conn:
            load_id = _insert_log(
                conn, db, table, sha, size, is_synthetic, "failed", started, read, 0,
                f"{type(exc).__name__}: {exc}",
            )  # fmt: skip
            _insert_rejects(conn, db, load_id, read)
        log.error("%-22s FAILED (load_id=%s): %s", table.name, load_id, exc)
        raise IngestionError(f"Loading {table.file_name} failed: {exc}") from exc

    log.info(
        "%-22s loaded %8d rows, %d rejected (load_id=%d)",
        table.name,
        loaded,
        len(read.rejects),
        load_id,
    )
    return LoadResult(
        table.name,
        table.file_name,
        "succeeded",
        load_id,
        read.records_read,
        loaded,
        len(read.rejects),
    )


def ingest_directory(
    engine: Engine,
    db: DatabaseSettings,
    source_dir: Path,
    max_reject_ratio: float = DEFAULT_MAX_REJECT_RATIO,
    *,
    allow_synthetic: bool = False,
) -> list[LoadResult]:
    """Validate and load all nine files from ``source_dir`` into the raw layer.

    ``allow_synthetic`` must be True to load synthetic data; it protects the
    real schemas even if a synthetic folder lost its manifest. Anything that is not
    synthetic never leaves this computer: a remote server is refused.
    """
    assert_source_dir(source_dir)
    synthetic = is_synthetic_dir(source_dir)
    if not synthetic and db.is_remote:
        raise IngestionError(
            f"{source_dir} holds original data; refusing to send it to the remote server "
            f"{db.host}. Only synthetic data may leave this computer."
        )
    if synthetic and not allow_synthetic:
        raise IngestionError(
            f"{source_dir} holds SYNTHETIC data; refusing to load it into {db.raw_schema}. "
            "Synthetic data may only be loaded into test schemas (--schema-prefix)."
        )
    with engine.connect() as conn:
        kinds = _dataset_kinds(conn, db)
    if kinds and kinds != {synthetic}:
        existing = "synthetic" if True in kinds else "real"
        incoming = "synthetic" if synthetic else "real"
        raise IngestionError(
            f"Schema {db.raw_schema} already holds {existing} data; refusing to load "
            f"{incoming} data into it. Use a separate schema set (--schema-prefix)."
        )
    log.info(
        "Ingesting %s data from %s into %s",
        "SYNTHETIC" if synthetic else "real",
        source_dir,
        db.raw_schema,
    )
    return [
        ingest_file(engine, db, source_dir / table.file_name, table, synthetic, max_reject_ratio)
        for table in ALL_TABLES
    ]
