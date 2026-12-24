"""Unit tests for reading SHOW GRANTS (lines copied from MySQL 8.0/8.4 and TiDB 7.5/8.5)."""

from __future__ import annotations

import subprocess
import sys
from typing import Any, cast
from unittest.mock import MagicMock

import pytest
from sqlalchemy import Connection

from olist_analytics.admin import MUTATING, RAW_REQUIRED, _raw_rights
from olist_analytics.grants import (
    SYSTEM_SCHEMA_WRITE,
    GrantError,
    rights_on_schema,
    schema_matches,
)

RAW = "olist_raw"
MYSQL = [
    "GRANT USAGE ON *.* TO `olist_app`@`localhost`",
    "GRANT SELECT, INSERT ON `olist_raw`.* TO `olist_app`@`localhost`",
    "GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP ON `olist_staging`.* "
    "TO `olist_app`@`localhost`",
    "GRANT SELECT, INSERT, CREATE, DROP, REFERENCES ON `olist_test_raw`.* "
    "TO `olist_app`@`localhost`",
]
TIDB = [
    "GRANT USAGE ON *.* TO 'olist_app'@'%'",
    "GRANT SELECT,INSERT ON `olist_raw`.* TO 'olist_app'@'%'",
    "GRANT SELECT,INSERT,UPDATE,DELETE,CREATE,DROP ON `olist_staging`.* TO 'olist_app'@'%'",
    "GRANT SELECT,INSERT,CREATE,DROP,REFERENCES ON `olist_test_raw`.* TO 'olist_app'@'%'",
]


@pytest.mark.parametrize("grants", [MYSQL, TIDB], ids=["mysql", "tidb"])
def test_project_grants_are_read_the_same_on_both_servers(grants: list[str]) -> None:
    raw = rights_on_schema(grants, RAW)
    assert raw.granted == raw.schema_wide == RAW_REQUIRED
    assert rights_on_schema(grants, "olist_test_raw").granted == {
        "SELECT",
        "INSERT",
        "CREATE",
        "DROP",
        "REFERENCES",
    }
    assert rights_on_schema(grants, "unrelated").granted == frozenset()


@pytest.mark.parametrize(
    ("line", "found"),
    [
        ("GRANT UPDATE ON *.* TO `u`@`%`", "UPDATE"),
        ("GRANT PROCESS ON *.* TO 'u'@'%' WITH GRANT OPTION", "GRANT OPTION"),
        ("GRANT DELETE ON `olist%`.* TO `u`@`%`", "DELETE"),
        (r"GRANT DROP ON `olist\_raw`.* TO `u`@`%`", "DROP"),
        ("GRANT ALTER ON `OLIST_RAW`.* TO `u`@`%`", "ALTER"),
        ("GRANT DELETE ON `olist_raw`.`orders` TO `u`@`%`", "DELETE"),
        ("GRANT UPDATE (`order_status`) ON `olist_raw`.`orders` TO `u`@`%`", "UPDATE"),
        ("GRANT SELECT (`a`, `b`), UPDATE (`a`) ON `olist_raw`.`t` TO `u`@`%`", "UPDATE"),
        ("GRANT UPDATE(a) ON `olist_raw`.`t` TO 'u'@'%'", "UPDATE"),
        ("GRANT SELECT (` ON *.* TO `), UPDATE ON `olist_raw`.`t` TO `u`@`%`", "UPDATE"),
        ("GRANT EXECUTE ON PROCEDURE `olist_raw`.`p` TO `u`@`%`", "EXECUTE"),
        ("GRANT ALL PRIVILEGES ON `olist_raw`.* TO `u`@`%`", "ALL PRIVILEGES"),
        ("GRANT BACKUP_ADMIN,FLUSH_TABLES ON *.* TO `u`@`%`", "FLUSH_TABLES"),
        ("GRANT `writer`@`%` TO `u`@`%`", "ROLE MEMBERSHIP"),
        ("GRANT 'writer'@'%' TO 'u'@'%'", "ROLE MEMBERSHIP"),
        ("GRANT PROXY ON ``@`` TO `root`@`localhost` WITH GRANT OPTION", "PROXY"),
    ],
)
def test_every_route_to_more_rights_is_seen(line: str, found: str) -> None:
    assert found in rights_on_schema([*MYSQL, line], RAW).granted


@pytest.mark.parametrize(
    "line",
    [
        "GRANT UPDATE ON `mysql`.* TO `u`@`%`",
        "GRANT SELECT,INSERT ON `mysql`.* TO 'u'@'%'",
        "GRANT INSERT ON `mysql`.`tables_priv` TO `u`@`%`",
        "GRANT UPDATE (`Update_priv`) ON `mysql`.`db` TO `u`@`%`",
        "GRANT ALL PRIVILEGES ON `mysql`.* TO `u`@`%`",
        "GRANT DELETE ON `my%`.* TO `u`@`%`",
        "GRANT INSERT ON *.* TO `u`@`%`",  # INSERT is fine on raw, not on mysql.*
    ],
)
def test_write_access_to_the_grant_tables_is_reported(line: str) -> None:
    assert SYSTEM_SCHEMA_WRITE in rights_on_schema([*MYSQL, line], RAW).granted


def test_reading_the_system_schema_is_not_write_access() -> None:
    lines = [*MYSQL, "GRANT SELECT ON `mysql`.* TO `u`@`%`", "GRANT SELECT, PROCESS ON *.* TO `u`"]
    assert rights_on_schema(lines, RAW).granted == RAW_REQUIRED | {"PROCESS"}


@pytest.mark.parametrize(
    "line",
    [
        "GRANT EXECUTE ON `olist_staging`.* TO `u`@`%`",
        "GRANT EXECUTE ON PROCEDURE `olist_staging`.`p` TO `u`@`%`",
        "GRANT ALL PRIVILEGES ON `olist_staging`.* TO `u`@`%`",  # includes EXECUTE
    ],
)
def test_execute_is_reported_in_any_schema(line: str) -> None:
    """An administrator's routine may change raw data with the administrator's rights."""
    rights = rights_on_schema([*MYSQL, line], RAW)
    assert rights.granted == RAW_REQUIRED | {"EXECUTE"}
    assert rights.schema_wide == RAW_REQUIRED


def test_table_and_column_grants_do_not_satisfy_the_required_rights() -> None:
    grants = [
        "GRANT SELECT, INSERT ON `olist_raw`.`orders` TO `u`@`%`",
        "GRANT SELECT (`a`) ON `olist_raw`.`t` TO `u`@`%`",
    ]
    rights = rights_on_schema(grants, RAW)
    assert rights.granted == {"SELECT", "INSERT"}
    assert rights.schema_wide == frozenset()


@pytest.mark.parametrize(
    ("pattern", "schema", "expected"),
    [
        ("olist_raw", "olist_raw", True),
        ("olist_raw", "olistXraw", True),
        (r"olist\_raw", "olist_raw", True),
        (r"olist\_raw", "olistXraw", False),
        ("%", "olist_raw", True),
        ("olist_test_raw", "olist_raw", False),
        ("olist_staging", "olist_raw", False),
        ("olist.raw", "olist_raw", False),
    ],
)
def test_schema_patterns(pattern: str, schema: str, expected: bool) -> None:
    assert schema_matches(pattern, schema) is expected


@pytest.mark.parametrize(
    "line",
    [
        "REVOKE SELECT ON `olist_raw`.* FROM `u`@`%`",  # partial_revokes
        "GRANT SELECT ON olist_raw.* TO u",
        "something new",
    ],
)
def test_unknown_lines_fail_closed(line: str) -> None:
    with pytest.raises(GrantError, match="Cannot interpret"):
        rights_on_schema([line], RAW)


def test_long_unreadable_names_fail_at_once() -> None:
    """In its own process, because a runaway regular expression cannot be interrupted."""
    code = (
        "from olist_analytics.grants import GrantError, rights_on_schema\n"
        "for name in ('a``' * 5000, '``' * 5000 + '`) ON'):\n"
        "    try:\n"
        "        rights_on_schema(['GRANT SELECT (`' + name], 'olist_raw')\n"
        "    except GrantError:\n"
        "        print('refused')\n"
    )
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=30, check=True
    )
    assert done.stdout.split() == ["refused", "refused"]


def test_doubled_backticks_in_names_are_read() -> None:
    line = "GRANT UPDATE (`a``b`, `````) ON x.* TO `) ON `olist_raw`.`t``x` TO `u`@`%`"
    assert "UPDATE" in rights_on_schema([line], RAW).granted


def test_unknown_lines_do_not_leak_what_follows_the_account() -> None:
    line = "GRANT ? ON *.* TO 'u'@'%' IDENTIFIED BY PASSWORD '*HASH'"
    with pytest.raises(GrantError) as info:
        rights_on_schema([line], RAW)
    assert "HASH" not in str(info.value)


def test_all_privileges_is_reported_as_every_mutating_right() -> None:
    conn = MagicMock()
    conn.execute.return_value.scalars.return_value = [
        "GRANT ALL PRIVILEGES ON `olist_raw`.* TO `u`@`%`"
    ]
    rights = _raw_rights(cast(Connection, cast(Any, conn)), RAW)
    assert rights.schema_wide == RAW_REQUIRED | MUTATING
    assert rights.granted == RAW_REQUIRED | MUTATING | {"EXECUTE"}
