"""Administrator tasks, kept apart from the regular pipeline user.

    olist-admin migrate            [--schema-prefix P]   create / migrate the raw layer
    olist-admin check-permissions  [--schema-prefix P]   verify the pipeline user's rights

The regular pipeline account (``OLIST_DB_USER``, normally ``olist_app``) may
only SELECT and INSERT in the raw schema: it can never UPDATE, DELETE,
TRUNCATE, ALTER or DROP raw source records. Creating raw tables and other
schema changes therefore run here, with a separate administrator account:

* ``OLIST_DB_ADMIN_USER``      (default ``olist_admin``)
* ``OLIST_DB_ADMIN_PASSWORD``  (environment or ``.env``; otherwise prompted)

Host, port, schemas and TLS settings are shared with the pipeline settings.
The admin password is never printed or logged.
"""

from __future__ import annotations

import argparse
import getpass
import sys
from collections.abc import Mapping
from dataclasses import dataclass, replace

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from olist_analytics.config import (
    ConfigError,
    DatabaseSettings,
    Settings,
    env_values,
    load_settings,
)
from olist_analytics.db import is_access_denied, make_engine, quote_identifier
from olist_analytics.grants import ALL_PRIVILEGES, GrantError, SchemaRights, rights_on_schema
from olist_analytics.ingestion import migrate_raw_layer, raw_layer_status
from olist_analytics.logging_utils import configure_logging, get_logger

log = get_logger(__name__)

DEFAULT_ADMIN_USER = "olist_admin"
TEST_PREFIX = "olist_test"

# Privileges the pipeline user needs in the raw schema.
RAW_REQUIRED = frozenset({"SELECT", "INSERT"})
# Extra privileges tolerated on the disposable TEST raw schema only, so tests
# can create and reset their tables. Data stays insert-only there as well.
TEST_RAW_EXTRA = frozenset({"CREATE", "DROP", "REFERENCES"})
# On another computer that schema is a copy that stays: the pipeline creates its
# tables, no test resets them, and nothing may drop them.
REMOTE_TEST_RAW_EXTRA = TEST_RAW_EXTRA - {"DROP"}
# Privileges that only show metadata. Anything else beyond the sets above is
# reported as forbidden, including privileges this code has never heard of.
TOLERATED = frozenset({"SHOW VIEW", "SHOW DATABASES", "PROCESS"})
# Privileges that can change or remove stored rows or table definitions
# (what ALL PRIVILEGES stands for in a report).
MUTATING = frozenset(
    {
        "UPDATE",
        "DELETE",
        "DROP",
        "ALTER",
        "CREATE",
        "INDEX",
        "TRIGGER",
        "REFERENCES",
        "CREATE VIEW",
        "CREATE ROUTINE",
        "ALTER ROUTINE",
        "EVENT",
        "LOCK TABLES",
        "SUPER",
        "FILE",
        "SHUTDOWN",
        "CREATE USER",
        "GRANT OPTION",
    }
)


class AdminError(RuntimeError):
    """Raised for administrator set-up problems."""


def admin_settings(
    settings: Settings,
    *,
    environ: Mapping[str, str] | None = None,
    prompt: bool = True,
) -> Settings:
    """Copy of ``settings`` that connects as the administrator account.

    Reads ``OLIST_DB_ADMIN_USER`` / ``OLIST_DB_ADMIN_PASSWORD`` from the
    environment, then ``.env``. Without a password it prompts (interactive
    terminals only) or raises :class:`AdminError`.
    """
    values = env_values(settings.project_root / ".env", environ)
    user = values.get("OLIST_DB_ADMIN_USER", DEFAULT_ADMIN_USER).strip() or DEFAULT_ADMIN_USER
    password = values.get("OLIST_DB_ADMIN_PASSWORD", "")
    if not password:
        if not (prompt and sys.stdin.isatty()):
            raise AdminError(
                "OLIST_DB_ADMIN_PASSWORD is not set. Set it in the environment, or run "
                "olist-admin in a terminal to be prompted for it."
            )
        password = getpass.getpass(f"MySQL password for {user}@{settings.db.host}: ")
    if user == settings.db.user:
        raise AdminError(f"The administrator account must differ from the pipeline user {user!r}.")
    return replace(settings, db=replace(settings.db, user=user, password=password))


@dataclass(frozen=True, slots=True)
class PermissionReport:
    """The pipeline user's effective rights in one raw schema."""

    schema: str
    granted: frozenset[str]
    forbidden_granted: frozenset[str]
    missing_required: frozenset[str]
    update_denied: bool
    delete_denied: bool

    @property
    def ok(self) -> bool:
        return (
            not self.forbidden_granted
            and not self.missing_required
            and self.update_denied
            and self.delete_denied
        )


def _raw_rights(conn: Connection, schema: str) -> SchemaRights:
    """Rights of the CURRENT user on ``schema`` from grants at every level."""
    rights = rights_on_schema(
        [str(line) for line in conn.execute(text("SHOW GRANTS")).scalars()], schema
    )

    def expand(names: frozenset[str]) -> frozenset[str]:
        if ALL_PRIVILEGES in names:
            return (names - {ALL_PRIVILEGES}) | RAW_REQUIRED | MUTATING
        return names

    return SchemaRights(expand(rights.granted), expand(rights.schema_wide))


def _denied(conn: Connection, statement: str) -> bool:
    """Run a statement that changes nothing even if allowed; True if the server denies it."""
    try:
        conn.execute(text(statement))
    except DBAPIError as exc:
        if is_access_denied(exc):
            return True
        raise
    return False


def check_raw_permissions(
    engine: Engine, db: DatabaseSettings, *, test_schema: bool
) -> PermissionReport:
    """Inspect and probe the raw-schema rights of the user ``engine`` connects as.

    The UPDATE / DELETE probes use ``WHERE 1 = 0`` inside a transaction that is
    rolled back, so they cannot change data even when (wrongly) permitted.
    """
    log_table = f"{quote_identifier(db.raw_schema)}.{quote_identifier('etl_load_log')}"
    with engine.connect() as conn:
        rights = _raw_rights(conn, db.raw_schema)
        conn.rollback()
        tx = conn.begin()
        try:
            update_denied = _denied(
                conn,
                f"UPDATE {log_table} SET message = message WHERE 1 = 0",  # noqa: S608
            )
            delete_denied = _denied(conn, f"DELETE FROM {log_table} WHERE 1 = 0")  # noqa: S608
        finally:
            tx.rollback()
    extra = REMOTE_TEST_RAW_EXTRA if db.is_remote else TEST_RAW_EXTRA
    allowed = RAW_REQUIRED | (extra if test_schema else frozenset())
    return PermissionReport(
        schema=db.raw_schema,
        granted=rights.granted,
        forbidden_granted=frozenset(rights.granted - allowed - TOLERATED),
        missing_required=frozenset(RAW_REQUIRED - rights.schema_wide),
        update_denied=update_denied,
        delete_denied=delete_denied,
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="olist-admin", description="Administrator tasks (schema set-up and migrations)."
    )
    parser.add_argument("command", choices=("migrate", "check-permissions"))
    parser.add_argument(
        "--schema-prefix",
        help="Use <prefix>_raw / _staging / _warehouse instead of the configured schemas.",
    )
    return parser


def _migrate(settings: Settings) -> int:
    admin = admin_settings(settings)
    engine = make_engine(admin)
    try:
        migrate_raw_layer(engine, admin.db, admin.project_root)
        with engine.connect() as conn:
            missing, wrong = raw_layer_status(conn, admin.db)
    finally:
        engine.dispose()
    if missing or wrong:
        print(f"Migration incomplete: missing={missing} wrong_collation={wrong}", file=sys.stderr)
        return 1
    print(f"Raw layer {admin.db.raw_schema} is migrated and ready.")
    return 0


def _check(settings: Settings, test_schema: bool) -> int:
    engine = make_engine(settings)
    try:
        report = check_raw_permissions(engine, settings.db, test_schema=test_schema)
    finally:
        engine.dispose()
    print(f"Pipeline user {settings.db.user!r} on {report.schema}:")
    print(f"  granted:            {', '.join(sorted(report.granted)) or '(none)'}")
    print(f"  forbidden granted:  {', '.join(sorted(report.forbidden_granted)) or 'none'}")
    print(f"  missing required:   {', '.join(sorted(report.missing_required)) or 'none'}")
    print(f"  UPDATE denied:      {report.update_denied}")
    print(f"  DELETE denied:      {report.delete_denied}")
    print("OK: raw source records are insert-only." if report.ok else "FAILED")
    return 0 if report.ok else 1


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        settings = load_settings()
        if args.schema_prefix:
            settings = replace(settings, db=settings.db.with_schema_prefix(args.schema_prefix))
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    configure_logging(settings.log_level)
    try:
        if args.command == "migrate":
            return _migrate(settings)
        return _check(settings, test_schema=args.schema_prefix == TEST_PREFIX)
    except (AdminError, ConfigError, GrantError) as exc:
        print(f"olist-admin: {exc}", file=sys.stderr)
        return 2
    except DBAPIError as exc:
        print(f"olist-admin: database error: {exc.orig}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
