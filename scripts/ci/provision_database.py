"""Provision a DISPOSABLE test database server (MySQL 8 or TiDB) for CI.

    OLIST_DISPOSABLE_DB=1 python scripts/ci/provision_database.py --port 3306

Runs the project's own set-up script and account templates, so CI verifies
exactly what an administrator runs by hand:

1. ``sql/setup/01_create_schemas.sql``
2. ``config/mysql/create_admin_user.example.sql``
3. ``config/mysql/create_app_user.example.sql`` (TiDB: the file in ``config/tidb``)

The only differences are the ones the templates document: random passwords
replace the placeholders, and the accounts are created for host ``'%'``
because a client outside the container never connects as ``localhost``.

Safety: the script refuses to run unless ``OLIST_DISPOSABLE_DB=1`` is set, the
server is on the loopback interface, and no ``olist_*`` schema holds a table.
Passwords are masked in the GitHub Actions log and written only to the file
given by ``--env-file`` (default: ``$GITHUB_ENV``).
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
    """Refuse a server that already holds project tables."""
    cursor.execute(
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema LIKE 'olist%'"
    )
    row = cursor.fetchone()
    if row is None or int(row[0]) != 0:
        raise ProvisionError("The server already holds olist_* tables; refusing to provision it.")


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


def provision(host: str, port: int, root_password: str, timeout: float) -> dict[str, str]:
    """Create schemas and accounts; return the settings the pipeline needs."""
    admin_password, app_password = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    connection = wait_for_server(host, port, root_password, timeout)
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT VERSION()")
            version = str((cursor.fetchone() or ("unknown",))[0])
            assert_disposable(cursor)
            is_tidb = "TiDB" in version
            if is_tidb:
                configure_tidb(cursor)
            config = ROOT / "config"
            setup = ROOT / "sql" / "setup" / "01_create_schemas.sql"
            for statement in [
                *split_sql_statements(setup.read_text(encoding="utf-8")),
                *render_template(
                    config / "mysql" / "create_admin_user.example.sql",
                    ADMIN_USER,
                    "<ADMIN_PASSWORD>",
                    admin_password,
                ),
                *render_template(
                    config / ("tidb" if is_tidb else "mysql") / "create_app_user.example.sql",
                    APP_USER,
                    "<STRONG_PASSWORD>",
                    app_password,
                ),
            ]:
                cursor.execute(statement)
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
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Provision a disposable CI database server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--timeout", type=float, default=120, help="Seconds to wait for the server")
    parser.add_argument("--env-file", type=Path, help="Where to append settings ($GITHUB_ENV)")
    args = parser.parse_args(argv)

    env_file = args.env_file or (
        Path(os.environ["GITHUB_ENV"]) if os.environ.get("GITHUB_ENV") else None
    )
    try:
        if os.environ.get("OLIST_DISPOSABLE_DB") != "1":
            raise ProvisionError("Set OLIST_DISPOSABLE_DB=1 to confirm the server is disposable.")
        if args.host not in LOOPBACK:
            raise ProvisionError(f"Only a loopback server may be provisioned, not {args.host}.")
        if env_file is None:
            raise ProvisionError("Give --env-file, or run inside GitHub Actions.")
        settings = provision(
            args.host, args.port, os.environ.get("OLIST_CI_ROOT_PASSWORD", ""), args.timeout
        )
    except (ProvisionError, pymysql.err.MySQLError) as exc:
        print(f"provision_database: {exc}", file=sys.stderr)
        return 1
    if os.environ.get("GITHUB_ACTIONS") == "true":
        for key, value in settings.items():
            if key.endswith("PASSWORD"):
                print(f"::add-mask::{value}")
    with env_file.open("a", encoding="utf-8", newline="\n") as handle:
        handle.writelines(f"{key}={value}\n" for key, value in settings.items())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
