"""Typed, validated runtime configuration.

Settings come from environment variables, optionally seeded from a ``.env``
file in the project root. Real environment variables always take precedence
over ``.env`` values. Secrets are never included in ``repr``, logs or the
``olist-check-config`` output.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from dotenv import dotenv_values

if TYPE_CHECKING:
    from sqlalchemy.engine import URL

VALID_ENVS = frozenset({"local", "cloud", "ci"})
VALID_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})
PLACEHOLDER_PASSWORDS = frozenset({"change_me", "changeme", "password"})
# MySQL identifiers are interpolated into DDL, so restrict them strictly.
_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_MASK = "********"

Layer = Literal["raw", "staging", "warehouse"]
LAYERS: tuple[Layer, ...] = ("raw", "staging", "warehouse")


class ConfigError(ValueError):
    """Raised when configuration is missing or invalid."""


def find_project_root(start: Path | None = None) -> Path:
    """Locate the project root (the folder holding this project's pyproject.toml).

    Resolution order: ``OLIST_PROJECT_ROOT`` env var, then the nearest parent of
    ``start`` (default: current directory), then the parent of this package's
    source tree. Falls back to the current directory.
    """
    override = os.environ.get("OLIST_PROJECT_ROOT")
    if override:
        return Path(override).expanduser().resolve()

    candidates = [(start or Path.cwd()).resolve(), Path(__file__).resolve().parent]
    for base in candidates:
        for folder in (base, *base.parents):
            marker = folder / "pyproject.toml"
            if marker.is_file() and 'name = "olist-analytics"' in marker.read_text(
                encoding="utf-8"
            ):
                return folder
    return Path.cwd().resolve()


def validate_identifier(value: str, setting: str) -> str:
    """Return ``value`` if it is a safe MySQL identifier, else raise ConfigError."""
    if not _IDENTIFIER_RE.fullmatch(value):
        raise ConfigError(
            f"{setting}={value!r} is not a valid schema name "
            "(letters, digits and underscores; max 64 chars; must not start with a digit)."
        )
    return value


@dataclass(frozen=True, slots=True)
class DatabaseSettings:
    """MySQL connection settings. The password is excluded from ``repr``."""

    host: str
    port: int
    user: str
    password: str = field(repr=False)
    raw_schema: str = "olist_raw"
    staging_schema: str = "olist_staging"
    warehouse_schema: str = "olist_warehouse"
    ssl_ca: Path | None = None

    def __post_init__(self) -> None:
        if not self.host:
            raise ConfigError("OLIST_DB_HOST must not be empty.")
        if not 1 <= self.port <= 65535:
            raise ConfigError(f"OLIST_DB_PORT={self.port} is outside 1-65535.")
        if not self.user:
            raise ConfigError("OLIST_DB_USER must not be empty.")
        validate_identifier(self.raw_schema, "OLIST_DB_RAW_SCHEMA")
        validate_identifier(self.staging_schema, "OLIST_DB_STAGING_SCHEMA")
        validate_identifier(self.warehouse_schema, "OLIST_DB_WAREHOUSE_SCHEMA")
        if len({self.raw_schema, self.staging_schema, self.warehouse_schema}) != 3:
            raise ConfigError(
                "OLIST_DB_RAW_SCHEMA, OLIST_DB_STAGING_SCHEMA and "
                "OLIST_DB_WAREHOUSE_SCHEMA must all differ."
            )

    def schema_for(self, layer: Layer) -> str:
        """Schema name of a pipeline layer."""
        return {
            "raw": self.raw_schema,
            "staging": self.staging_schema,
            "warehouse": self.warehouse_schema,
        }[layer]

    def with_schema_prefix(self, prefix: str) -> DatabaseSettings:
        """Copy using ``<prefix>_raw``, ``<prefix>_staging`` and ``<prefix>_warehouse``.

        Used by the integration tests so they never touch the real schemas.
        """
        validate_identifier(prefix, "schema prefix")
        return replace(
            self,
            raw_schema=f"{prefix}_raw",
            staging_schema=f"{prefix}_staging",
            warehouse_schema=f"{prefix}_warehouse",
        )

    @property
    def has_usable_password(self) -> bool:
        """True when a password is set and is not the template placeholder."""
        return bool(self.password) and self.password.lower() not in PLACEHOLDER_PASSWORDS

    def url(self, schema: str | None = None) -> URL:
        """Build a SQLAlchemy URL for PyMySQL (credentials are escaped safely).

        ``schema`` defaults to no database selected; pass one of the layer
        schemas (see :meth:`schema_for`) to connect to it.
        """
        if not self.has_usable_password:
            raise ConfigError(
                "OLIST_DB_PASSWORD is empty or still the template placeholder. "
                "Set a real password in your .env file."
            )
        from sqlalchemy.engine import URL  # local import keeps config import-light

        query: dict[str, str] = {"charset": "utf8mb4"}
        if self.ssl_ca is not None:
            query["ssl_ca"] = str(self.ssl_ca)
        return URL.create(
            drivername="mysql+pymysql",
            username=self.user,
            password=self.password,
            host=self.host,
            port=self.port,
            database=validate_identifier(schema, "schema") if schema else None,
            query=query,
        )

    def safe_summary(self) -> dict[str, str]:
        """Connection details suitable for logs; the password is masked."""
        return {
            "host": self.host,
            "port": str(self.port),
            "user": self.user,
            "password": _MASK if self.password else "(not set)",
            "raw_schema": self.raw_schema,
            "staging_schema": self.staging_schema,
            "warehouse_schema": self.warehouse_schema,
            "ssl_ca": str(self.ssl_ca) if self.ssl_ca else "(none)",
        }


@dataclass(frozen=True, slots=True)
class Settings:
    """All runtime settings for the project."""

    env: str
    log_level: str
    project_root: Path
    raw_data_dir: Path
    sample_data_dir: Path
    processed_data_dir: Path
    reports_dir: Path
    db: DatabaseSettings

    def safe_summary(self) -> dict[str, str]:
        """Human-readable summary with secrets masked."""
        summary = {
            "env": self.env,
            "log_level": self.log_level,
            "project_root": str(self.project_root),
            "raw_data_dir": str(self.raw_data_dir),
            "sample_data_dir": str(self.sample_data_dir),
            "processed_data_dir": str(self.processed_data_dir),
            "reports_dir": str(self.reports_dir),
        }
        summary.update({f"db.{k}": v for k, v in self.db.safe_summary().items()})
        return summary


def _resolve_path(value: str, root: Path) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (root / path).resolve()


def _parse_port(value: str) -> int:
    try:
        return int(value)
    except ValueError:
        raise ConfigError(f"OLIST_DB_PORT={value!r} is not an integer.") from None


def env_values(env_file: Path, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Values of ``env_file``, if it exists, overlaid with the environment.

    Unlike ``load_dotenv``, this never mutates ``os.environ``.
    """
    file_values = {k: v for k, v in dotenv_values(env_file).items() if v is not None}
    return {**file_values, **(os.environ if environ is None else environ)}


def load_settings(
    env_file: Path | None = None,
    environ: Mapping[str, str] | None = None,
    project_root: Path | None = None,
) -> Settings:
    """Load settings from ``.env`` (if present) overlaid with the environment.

    Args:
        env_file: Explicit ``.env`` path. Defaults to ``<project_root>/.env``.
        environ: Environment mapping; defaults to ``os.environ``. Mainly for tests.
        project_root: Explicit project root; defaults to :func:`find_project_root`.
    """
    root = (project_root or find_project_root()).resolve()
    values = env_values(env_file if env_file is not None else root / ".env", environ)

    def get(key: str, default: str) -> str:
        return values.get(key, default).strip()

    env = get("OLIST_ENV", "local").lower()
    if env not in VALID_ENVS:
        raise ConfigError(f"OLIST_ENV={env!r} must be one of {sorted(VALID_ENVS)}.")
    log_level = get("OLIST_LOG_LEVEL", "INFO").upper()
    if log_level not in VALID_LOG_LEVELS:
        raise ConfigError(
            f"OLIST_LOG_LEVEL={log_level!r} must be one of {sorted(VALID_LOG_LEVELS)}."
        )

    ssl_ca = get("OLIST_DB_SSL_CA", "")
    db = DatabaseSettings(
        host=get("OLIST_DB_HOST", "127.0.0.1"),
        port=_parse_port(get("OLIST_DB_PORT", "3306")),
        user=get("OLIST_DB_USER", "olist_app"),
        # Passwords are not stripped: surrounding spaces may be intentional.
        password=values.get("OLIST_DB_PASSWORD", ""),
        raw_schema=get("OLIST_DB_RAW_SCHEMA", "olist_raw"),
        staging_schema=get("OLIST_DB_STAGING_SCHEMA", "olist_staging"),
        warehouse_schema=get("OLIST_DB_WAREHOUSE_SCHEMA", "olist_warehouse"),
        ssl_ca=_resolve_path(ssl_ca, root) if ssl_ca else None,
    )
    return Settings(
        env=env,
        log_level=log_level,
        project_root=root,
        raw_data_dir=_resolve_path(get("OLIST_RAW_DATA_DIR", "data/raw"), root),
        sample_data_dir=_resolve_path(get("OLIST_SAMPLE_DATA_DIR", "data/sample"), root),
        processed_data_dir=_resolve_path(get("OLIST_PROCESSED_DATA_DIR", "data/processed"), root),
        reports_dir=_resolve_path(get("OLIST_REPORTS_DIR", "reports"), root),
        db=db,
    )


def main() -> int:
    """CLI: print the effective configuration with secrets masked."""
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1
    width = max(len(k) for k in settings.safe_summary())
    for key, value in settings.safe_summary().items():
        print(f"{key:<{width}}  {value}")
    if not settings.db.has_usable_password:
        print("\nWarning: OLIST_DB_PASSWORD is not set to a real value.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
