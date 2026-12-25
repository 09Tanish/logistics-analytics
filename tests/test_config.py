"""Tests for configuration loading and secret handling."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from olist_analytics.config import ConfigError, DatabaseSettings, load_settings

SECRET = "s3cr3t:@/?#pass word"


def _write_env(tmp_path: Path, content: str) -> Path:
    env_file = tmp_path / ".env"
    env_file.write_text(content, encoding="utf-8")
    return env_file


def test_defaults_without_env_file(tmp_path: Path) -> None:
    settings = load_settings(env_file=tmp_path / "missing.env", environ={}, project_root=tmp_path)
    assert settings.env == "local"
    assert settings.log_level == "INFO"
    assert settings.db.host == "127.0.0.1"
    assert settings.db.port == 3306
    assert settings.db.raw_schema == "olist_raw"
    assert settings.db.staging_schema == "olist_staging"
    assert settings.db.warehouse_schema == "olist_warehouse"
    assert settings.raw_data_dir == (tmp_path / "data" / "raw").resolve()
    assert settings.reports_dir == (tmp_path / "reports").resolve()


def test_env_file_is_read_and_environment_overrides_it(tmp_path: Path) -> None:
    env_file = _write_env(tmp_path, "OLIST_DB_PORT=3307\nOLIST_DB_USER=from_file\n")
    settings = load_settings(
        env_file=env_file, environ={"OLIST_DB_USER": "from_env"}, project_root=tmp_path
    )
    assert settings.db.port == 3307
    assert settings.db.user == "from_env"


def test_load_settings_does_not_mutate_os_environ(tmp_path: Path) -> None:
    env_file = _write_env(tmp_path, "OLIST_TEST_ONLY_MARKER=1\n")
    load_settings(env_file=env_file, environ={}, project_root=tmp_path)
    assert "OLIST_TEST_ONLY_MARKER" not in os.environ


def test_relative_and_absolute_data_dirs(tmp_path: Path) -> None:
    absolute = tmp_path / "elsewhere"
    settings = load_settings(
        env_file=tmp_path / "missing.env",
        environ={"OLIST_RAW_DATA_DIR": str(absolute), "OLIST_SAMPLE_DATA_DIR": "custom/sample"},
        project_root=tmp_path,
    )
    assert settings.raw_data_dir == absolute
    assert settings.sample_data_dir == (tmp_path / "custom" / "sample").resolve()


def test_password_never_appears_in_repr_or_summary(tmp_path: Path) -> None:
    settings = load_settings(
        env_file=tmp_path / "missing.env",
        environ={"OLIST_DB_PASSWORD": SECRET},
        project_root=tmp_path,
    )
    assert SECRET not in repr(settings)
    assert SECRET not in repr(settings.db)
    assert SECRET not in str(settings.safe_summary())
    assert settings.safe_summary()["db.password"] == "********"


def test_url_escapes_special_characters_and_hides_password(tmp_path: Path) -> None:
    settings = load_settings(
        env_file=tmp_path / "missing.env",
        environ={"OLIST_DB_PASSWORD": SECRET},
        project_root=tmp_path,
    )
    url = settings.db.url(settings.db.raw_schema)
    assert url.password == SECRET
    assert url.database == "olist_raw"
    assert url.query["charset"] == "utf8mb4"
    assert SECRET not in str(url)  # SQLAlchemy masks the password when rendered


@pytest.mark.parametrize("password", ["", "change_me", "CHANGE_ME"])
def test_url_refuses_missing_or_placeholder_password(password: str) -> None:
    db = DatabaseSettings(host="localhost", port=3306, user="u", password=password)
    assert not db.has_usable_password
    with pytest.raises(ConfigError, match="OLIST_DB_PASSWORD"):
        db.url()


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("OLIST_DB_PORT", "abc", "not an integer"),
        ("OLIST_DB_PORT", "70000", "outside"),
        ("OLIST_DB_RAW_SCHEMA", "olist-raw; DROP DATABASE x", "not a valid schema name"),
        ("OLIST_DB_STAGING_SCHEMA", "olist_raw", "must all differ"),
        ("OLIST_DB_WAREHOUSE_SCHEMA", "olist_staging", "must all differ"),
        ("OLIST_DB_WAREHOUSE_SCHEMA", "bad`name", "not a valid schema name"),
        ("OLIST_ENV", "production", "OLIST_ENV"),
        ("OLIST_LOG_LEVEL", "verbose", "OLIST_LOG_LEVEL"),
        ("OLIST_DB_HOST", "", "OLIST_DB_HOST"),
    ],
)
def test_invalid_settings_are_rejected(tmp_path: Path, key: str, value: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        load_settings(
            env_file=tmp_path / "missing.env", environ={key: value}, project_root=tmp_path
        )


def test_url_rejects_unsafe_schema_argument() -> None:
    db = DatabaseSettings(host="localhost", port=3306, user="u", password="a-real-password")
    with pytest.raises(ConfigError):
        db.url("bad name")


def test_env_example_lists_every_setting(project_root: Path) -> None:
    template = (project_root / ".env.example").read_text(encoding="utf-8")
    for key in (
        "OLIST_ENV",
        "OLIST_LOG_LEVEL",
        "OLIST_RAW_DATA_DIR",
        "OLIST_SAMPLE_DATA_DIR",
        "OLIST_PROCESSED_DATA_DIR",
        "OLIST_DB_HOST",
        "OLIST_DB_PORT",
        "OLIST_DB_USER",
        "OLIST_DB_PASSWORD",
        "OLIST_DB_RAW_SCHEMA",
        "OLIST_DB_STAGING_SCHEMA",
        "OLIST_DB_WAREHOUSE_SCHEMA",
        "OLIST_REPORTS_DIR",
        "OLIST_DB_SSL_CA",
        "OLIST_DB_ADMIN_USER",
        "OLIST_DB_ADMIN_PASSWORD",
        "OLIST_DB_BI_USER",
        "OLIST_DB_BI_PASSWORD",
    ):
        assert f"{key}=" in template, key
    assert "OLIST_DB_DW_SCHEMA" not in template  # replaced by the three-layer settings
    # The template must only ever contain the placeholder password.
    assert "OLIST_DB_PASSWORD=change_me" in template


def test_schema_for_maps_each_layer(tmp_path: Path) -> None:
    db = load_settings(env_file=tmp_path / "missing.env", environ={}, project_root=tmp_path).db
    assert {layer: db.schema_for(layer) for layer in ("raw", "staging", "warehouse")} == {
        "raw": "olist_raw",
        "staging": "olist_staging",
        "warehouse": "olist_warehouse",
    }


def test_with_schema_prefix_renames_every_layer_and_keeps_the_rest(tmp_path: Path) -> None:
    settings = load_settings(
        env_file=tmp_path / "missing.env",
        environ={"OLIST_DB_PASSWORD": SECRET, "OLIST_DB_PORT": "3307"},
        project_root=tmp_path,
    )
    test_db = settings.db.with_schema_prefix("olist_test")
    assert (test_db.raw_schema, test_db.staging_schema, test_db.warehouse_schema) == (
        "olist_test_raw",
        "olist_test_staging",
        "olist_test_warehouse",
    )
    assert test_db.port == 3307
    assert test_db.password == SECRET
    assert settings.db.raw_schema == "olist_raw"  # the original is unchanged


@pytest.mark.parametrize("prefix", ["", "bad prefix", "x`; DROP", "a" * 60])
def test_with_schema_prefix_rejects_unsafe_prefixes(tmp_path: Path, prefix: str) -> None:
    db = load_settings(env_file=tmp_path / "missing.env", environ={}, project_root=tmp_path).db
    with pytest.raises(ConfigError):
        db.with_schema_prefix(prefix)


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        ({}, "optional"),
        (
            {"OLIST_DB_HOST": "db.example.test"},
            "required, certificate checked with the authorities",
        ),
        ({"OLIST_DB_SSL_CA": "own/ca.pem"}, "required, certificate checked with {root}"),
    ],
)
def test_safe_summary_says_how_the_connection_is_protected(
    tmp_path: Path, environ: dict[str, str], expected: str
) -> None:
    settings = load_settings(
        env_file=tmp_path / "missing.env", environ=environ, project_root=tmp_path
    )
    root = tmp_path.resolve()
    assert settings.safe_summary()["db.tls"].startswith(expected.format(root=root))


def test_safe_summary_lists_all_three_schemas(tmp_path: Path) -> None:
    settings = load_settings(env_file=tmp_path / "missing.env", environ={}, project_root=tmp_path)
    summary = settings.safe_summary()
    assert {
        summary["db.raw_schema"],
        summary["db.staging_schema"],
        summary["db.warehouse_schema"],
    } == {
        "olist_raw",
        "olist_staging",
        "olist_warehouse",
    }
