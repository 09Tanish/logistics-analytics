"""Provision a DISPOSABLE test database server (MySQL 8 or TiDB) for CI.

    OLIST_DISPOSABLE_DB=1 python scripts/ci/provision_database.py --port 3306

Runs the project's own set-up script and account templates, so CI verifies
exactly what an administrator runs by hand:

1. ``sql/setup/01_create_schemas.sql``
2. ``config/mysql/create_admin_user.example.sql``
3. ``config/mysql/create_app_user.example.sql`` and ``create_bi_user.example.sql``
   (TiDB: the files in ``config/tidb``)

The only differences are the ones the templates document: random passwords
replace the placeholders, and the accounts are created for host ``'%'``
because a client outside the container never connects as ``localhost``.

It also creates the empty schema ``olist_disposable``, which marks the server as a
throwaway for the destructive permission test, and lets the pipeline account see it.

Safety: the script refuses to run unless ``OLIST_DISPOSABLE_DB=1`` is set, the
server is on the loopback interface, and the server is unused: no schema besides
the server's own, no table in ``test``, and no project account. Passwords are
masked in the GitHub Actions log, never printed in errors, and written only to
``$GITHUB_ENV`` or to a NEW file given by ``--env-file``; an existing file, such
as a developer's ``.env``, is refused.
"""

from __future__ import annotations

import argparse
import os
import secrets
import sys
import time
from pathlib import Path

import pymysql
from pymysql.connections import Connection
from pymysql.cursors import Cursor

from olist_analytics.db import split_sql_statements

ROOT = Path(__file__).resolve().parents[2]
LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
ADMIN_USER = "olist_admin"
APP_USER = "olist_app"
BI_USER = "olist_bi"
DISPOSABLE_MARKER = "olist_disposable"
# Schemas that MySQL and TiDB create themselves ("test": TiDB, always empty).
SYSTEM_SCHEMAS = frozenset(
    {
        "information_schema",
        "inspection_schema",
        "metrics_schema",
        "mysql",
        "performance_schema",
        "sys",
        "test",
    }
)
# TiDB Cloud Starter limits one query to 256 MiB. Synthetic data is far below
# that; this only keeps the CI server from being more generous than Starter.
TIDB_QUERY_MEMORY_BYTES = 256 * 1024 * 1024


class ProvisionError(RuntimeError):
    """Raised when the server is not a safe or usable provisioning target."""


def wait_for_server(host: str, port: int, password: str, timeout: float) -> Connection[Cursor]:
    """Connect as root, retrying until the server accepts logins."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            return pymysql.connect(
                host=host, port=port, user="root", password=password, autocommit=True
            )
        except pymysql.err.OperationalError as exc:
            if time.monotonic() > deadline:
                raise ProvisionError(
                    f"{host}:{port} not ready after {timeout:.0f}s: {exc}"
                ) from exc
            time.sleep(1)


def assert_disposable(cursor: Cursor) -> None:
    """Refuse a server that anybody has used, whatever the schemas are called."""
    cursor.execute("SELECT schema_name FROM information_schema.schemata")
    schemas = {str(row[0]) for row in cursor.fetchall()}
    if not schemas:
        raise ProvisionError("The server lists no schemas; refusing to provision it.")
    used = sorted(name for name in schemas if name.lower() not in SYSTEM_SCHEMAS)
    if used:
        raise ProvisionError(
            f"The server already has the schemas {', '.join(used)}; refusing to provision it."
        )
    cursor.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'test'")
    if cursor.fetchall():
        raise ProvisionError("The schema test holds tables; refusing to provision the server.")
    cursor.execute(
        "SELECT user, host FROM mysql.user WHERE user IN (%s, %s, %s)",
        (ADMIN_USER, APP_USER, BI_USER),
    )
    accounts = sorted(f"{user}@{host}" for user, host in cursor.fetchall())
    if accounts:
        raise ProvisionError(
            f"The accounts {', '.join(accounts)} already exist; refusing to provision the server."
        )


def configure_tidb(cursor: Cursor) -> None:
    """Enforce CHECK constraints (off by default in TiDB) and cap query memory."""
    cursor.execute("SET GLOBAL tidb_enable_check_constraint = ON")
    cursor.execute(f"SET GLOBAL tidb_mem_quota_query = {TIDB_QUERY_MEMORY_BYTES}")


def render_template(path: Path, user: str, placeholder: str, password: str) -> list[str]:
    """Statements of an account template with the password and host filled in."""
    local, anywhere = f"'{user}'@'localhost'", f"'{user}'@'%'"
    sql = path.read_text(encoding="utf-8")
    if placeholder not in sql or (local not in sql and anywhere not in sql):
        raise ProvisionError(f"{path.name} does not look like the expected account template.")
    return split_sql_statements(sql.replace(placeholder, password).replace(local, anywhere))


def execute(cursor: Cursor, statement: str) -> None:
    """Run a set-up statement; its error never quotes it, as it may hold a password."""
    try:
        cursor.execute(statement)
    except pymysql.err.MySQLError as exc:
        code = exc.args[0] if exc.args else "unknown"
        start = " ".join(statement.split()[:2])
        raise ProvisionError(f"Error {code} in a set-up statement ({start} ...).") from None


def mask_in_actions_log(*values: str) -> None:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        for value in values:
            print(f"::add-mask::{value}", flush=True)


def write_settings(path: Path, settings: dict[str, str], *, append: bool) -> None:
    """Append to ``$GITHUB_ENV``, or create a new file that only its owner can read."""
    flags = os.O_WRONLY | (os.O_APPEND if append else os.O_CREAT | os.O_EXCL)
    with os.fdopen(os.open(path, flags, 0o600), "a", encoding="utf-8", newline="\n") as handle:
        handle.writelines(f"{key}={value}\n" for key, value in settings.items())


def provision(host: str, port: int, root_password: str, timeout: float) -> dict[str, str]:
    """Create schemas and accounts; return the settings the pipeline needs."""
    admin_password, app_password, bi_password = (secrets.token_urlsafe(24) for _ in range(3))
    mask_in_actions_log(admin_password, app_password, bi_password)
    connection = wait_for_server(host, port, root_password, timeout)
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT VERSION()")
            version = str((cursor.fetchone() or ("unknown",))[0])
            assert_disposable(cursor)
            is_tidb = "TiDB" in version
            if is_tidb:
                configure_tidb(cursor)
            mysql_templates = ROOT / "config" / "mysql"
            templates = ROOT / "config" / "tidb" if is_tidb else mysql_templates
            setup = ROOT / "sql" / "setup" / "01_create_schemas.sql"
            for statement in [
                *split_sql_statements(setup.read_text(encoding="utf-8")),
                *render_template(
                    mysql_templates / "create_admin_user.example.sql",
                    ADMIN_USER,
                    "<ADMIN_PASSWORD>",
                    admin_password,
                ),
                *render_template(
                    templates / "create_app_user.example.sql",
                    APP_USER,
                    "<STRONG_PASSWORD>",
                    app_password,
                ),
                *render_template(
                    templates / "create_bi_user.example.sql",
                    BI_USER,
                    "<BI_PASSWORD>",
                    bi_password,
                ),
                f"CREATE DATABASE {DISPOSABLE_MARKER}",
                f"GRANT SELECT ON {DISPOSABLE_MARKER}.* TO '{APP_USER}'@'%'",
            ]:
                execute(cursor, statement)
    finally:
        connection.close()
    print(f"Provisioned {version} on {host}:{port}")
    return {
        "OLIST_ENV": "ci",
        "OLIST_DB_HOST": host,
        "OLIST_DB_PORT": str(port),
        "OLIST_DB_USER": APP_USER,
        "OLIST_DB_PASSWORD": app_password,
        "OLIST_DB_ADMIN_USER": ADMIN_USER,
        "OLIST_DB_ADMIN_PASSWORD": admin_password,
        "OLIST_DB_BI_USER": BI_USER,
        "OLIST_DB_BI_PASSWORD": bi_password,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Provision a disposable CI database server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--timeout", type=float, default=120, help="Seconds to wait for the server")
    parser.add_argument("--env-file", type=Path, help="NEW file for the settings")
    args = parser.parse_args(argv)

    github_env = Path(os.environ["GITHUB_ENV"]) if os.environ.get("GITHUB_ENV") else None
    env_file = args.env_file or github_env
    try:
        if os.environ.get("OLIST_DISPOSABLE_DB") != "1":
            raise ProvisionError("Set OLIST_DISPOSABLE_DB=1 to confirm the server is disposable.")
        if args.host not in LOOPBACK:
            raise ProvisionError(f"Only a loopback server may be provisioned, not {args.host}.")
        if env_file is None:
            raise ProvisionError("Give --env-file, or run inside GitHub Actions.")
        if env_file != github_env and os.path.lexists(env_file):
            raise ProvisionError(f"{env_file} already exists; refusing to change it.")
        settings = provision(
            args.host, args.port, os.environ.get("OLIST_CI_ROOT_PASSWORD", ""), args.timeout
        )
    except (ProvisionError, pymysql.err.MySQLError) as exc:
        print(f"provision_database: {exc}", file=sys.stderr)
        return 1
    write_settings(env_file, settings, append=env_file == github_env)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
