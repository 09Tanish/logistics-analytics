"""Unit tests for the administrator settings (no database needed)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock

import pymysql
import pytest
from sqlalchemy import TextClause
from sqlalchemy.exc import OperationalError

from helpers import REMOTE
from olist_analytics.admin import (
    DEFAULT_ADMIN_USER,
    MUTATING,
    RAW_REQUIRED,
    AdminError,
    admin_settings,
    check_raw_permissions,
)
from olist_analytics.config import Settings, load_settings
from olist_analytics.db import split_sql_statements

SECRET = "admin-" + "s3cret-value"  # built at runtime; not a real credential


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    env = {"OLIST_DB_PASSWORD": "app-" + "pw-value", "OLIST_DB_USER": "olist_app"}
    loaded = load_settings(env_file=tmp_path / "missing.env", environ=env, project_root=tmp_path)
    return replace(loaded, project_root=tmp_path)


def test_admin_settings_use_admin_account_and_keep_schemas(settings: Settings) -> None:
    admin = admin_settings(settings, environ={"OLIST_DB_ADMIN_PASSWORD": SECRET}, prompt=False)
    assert admin.db.user == DEFAULT_ADMIN_USER
    assert admin.db.password == SECRET
    assert admin.db.raw_schema == settings.db.raw_schema
    assert admin.db.host == settings.db.host
    assert SECRET not in repr(admin.db)
    assert SECRET not in str(admin.db.safe_summary())


def test_admin_settings_read_dotenv(settings: Settings) -> None:
    (settings.project_root / ".env").write_text(
        f"OLIST_DB_ADMIN_USER=root\nOLIST_DB_ADMIN_PASSWORD={SECRET}\n", encoding="utf-8"
    )
    admin = admin_settings(settings, environ={}, prompt=False)
    assert (admin.db.user, admin.db.password) == ("root", SECRET)


def test_admin_settings_require_a_password(settings: Settings) -> None:
    with pytest.raises(AdminError, match="OLIST_DB_ADMIN_PASSWORD"):
        admin_settings(settings, environ={}, prompt=False)


def test_admin_account_must_differ_from_pipeline_user(settings: Settings) -> None:
    with pytest.raises(AdminError, match="must differ"):
        admin_settings(
            settings,
            environ={"OLIST_DB_ADMIN_USER": "olist_app", "OLIST_DB_ADMIN_PASSWORD": SECRET},
            prompt=False,
        )


def test_required_raw_rights_exclude_every_mutation() -> None:
    assert {"SELECT", "INSERT"} == RAW_REQUIRED
    assert {"UPDATE", "DELETE", "DROP", "ALTER"} <= MUTATING
    assert not RAW_REQUIRED & MUTATING


@pytest.mark.parametrize(
    ("host", "drop", "ok"),
    [("127.0.0.1", ", DROP", True), (REMOTE, ", DROP", False), (REMOTE, "", True)],
)
def test_a_copy_on_another_computer_cannot_lose_its_raw_tables(
    settings: Settings, host: str, drop: str, ok: bool
) -> None:
    """Tests reset the raw tables, but only on this computer."""

    def execute(statement: TextClause) -> MagicMock:
        if str(statement) != "SHOW GRANTS":  # the probes of UPDATE and DELETE
            raise OperationalError("", None, pymysql.err.OperationalError(1142, "denied"))
        rights = f"SELECT, INSERT, CREATE, REFERENCES{drop}"
        line = f"GRANT {rights} ON `olist_test_raw`.* TO 'olist_app'@'%'"
        return MagicMock(scalars=lambda: [line])

    engine = MagicMock()
    engine.connect.return_value.__enter__.return_value.execute = execute
    db = replace(settings.db, host=host).with_schema_prefix("olist_test")
    report = check_raw_permissions(engine, db, test_schema=True)
    assert report.ok is ok
    assert report.forbidden_granted == (set() if ok else {"DROP"})


def test_tidb_template_grants_exactly_what_the_mysql_template_grants() -> None:
    config = Path(__file__).resolve().parents[1] / "config"
    mysql, tidb = (
        split_sql_statements((config / engine / "create_app_user.example.sql").read_text("utf-8"))
        for engine in ("mysql", "tidb")
    )
    expected = [
        s.replace("'localhost'", "'%'") for s in mysql if not s.startswith(("CREATE", "REVOKE"))
    ]
    assert len(expected) == 6
    assert tidb[1:] == expected
    # No IF NOT EXISTS: an existing account with broader rights must stop the script.
    assert tidb[0] == "CREATE USER 'olist_app'@'%' IDENTIFIED BY '<STRONG_PASSWORD>'"


def test_bi_templates_allow_reading_the_warehouse_and_nothing_else() -> None:
    config = Path(__file__).resolve().parents[1] / "config"
    mysql, tidb = (
        split_sql_statements((config / engine / "create_bi_user.example.sql").read_text("utf-8"))
        for engine in ("mysql", "tidb")
    )
    grants = [
        f"GRANT SELECT, SHOW VIEW ON {schema}.* TO 'olist_bi'@'localhost'"
        for schema in ("olist_warehouse", "olist_test_warehouse")
    ]
    assert mysql == [
        "CREATE USER IF NOT EXISTS 'olist_bi'@'localhost' IDENTIFIED BY '<BI_PASSWORD>'",
        "REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'olist_bi'@'localhost'",
        *grants,
    ]
    # No IF NOT EXISTS: an existing account with broader rights must stop the script.
    assert tidb == [
        "CREATE USER 'olist_bi'@'%' IDENTIFIED BY '<BI_PASSWORD>'",
        *(grant.replace("'localhost'", "'%'") for grant in grants),
    ]


def test_cloud_template_has_the_tested_rights_on_synthetic_schemas_only() -> None:
    root = Path(__file__).resolve().parents[1]
    schemas, app, bi, cloud = (
        split_sql_statements((root / name).read_text("utf-8"))
        for name in (
            "sql/setup/01_create_schemas.sql",
            "config/tidb/create_app_user.example.sql",
            "config/tidb/create_bi_user.example.sql",
            "config/tidb/setup_cloud.example.sql",
        )
    )
    tested = [
        statement.replace("'olist_", "'<PREFIX>.olist_")
        for statement in (*app, *bi)
        if statement.startswith("GRANT") and "olist_test_" in statement
    ]
    # The tests reset their raw tables. In the cloud nothing may drop raw records.
    assert "INSERT, CREATE, DROP, REFERENCES ON olist_test_raw.*" in tested[0]
    tested[0] = tested[0].replace(" DROP,", "")
    assert cloud == [
        *(statement for statement in schemas if "olist_test_" in statement),
        # One statement, so a refused password cannot leave a single account behind.
        "CREATE USER '<PREFIX>.olist_app'@'%' IDENTIFIED BY '<APP_PASSWORD>',\n"
        "            '<PREFIX>.olist_bi'@'%' IDENTIFIED BY '<BI_PASSWORD>'",
        *tested,
        "SET GLOBAL tidb_enable_check_constraint = ON",
    ]
    assert len(cloud) == 3 + 1 + 4 + 1


def test_grant_templates_keep_real_raw_insert_only() -> None:
    root = Path(__file__).resolve().parents[1]
    app = (root / "config/mysql/create_app_user.example.sql").read_text(encoding="utf-8")
    grants = [
        line for line in app.splitlines() if not line.startswith("--") and " ON olist_raw.*" in line
    ]
    assert grants == [
        "REVOKE IF EXISTS ALL PRIVILEGES ON olist_raw.* FROM 'olist_app'@'localhost';",
        "GRANT SELECT, INSERT ON olist_raw.* TO 'olist_app'@'localhost';",
    ]
    test_raw = [
        line
        for line in app.splitlines()
        if line.startswith("GRANT") and " ON olist_test_raw.*" in line
    ]
    assert test_raw == [
        "GRANT SELECT, INSERT, CREATE, DROP, REFERENCES ON olist_test_raw.* "
        "TO 'olist_app'@'localhost';"
    ]
    assert "ON *.*" not in app
    admin = (root / "config/mysql/create_admin_user.example.sql").read_text(encoding="utf-8")
    assert "<ADMIN_PASSWORD>" in admin
    assert "ON *.*" not in admin
    assert "WITH GRANT OPTION" not in admin
