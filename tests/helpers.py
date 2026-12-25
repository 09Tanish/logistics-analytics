"""Helpers shared by several test modules."""

from __future__ import annotations

import importlib.util
import socket
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from olist_analytics.config import LAYERS, Settings
from olist_analytics.db import is_access_denied, quote_identifier

ROOT = Path(__file__).resolve().parents[1]
TEST_PREFIX = "olist_test"
REMOTE = "db.example.test"  # a name that the code must treat as another computer


def resolve_remote_to_this_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let ``REMOTE`` lead to a server on this computer."""
    resolve: Callable[..., Any] = socket.getaddrinfo
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, *args, **kwargs: resolve(
            "127.0.0.1" if host == REMOTE else host, *args, **kwargs
        ),
    )


def load_ci_script(name: str) -> ModuleType:
    """Import a script from ``scripts/ci``, which is not a package."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "ci" / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def reset_test_schemas(engine: Engine, settings: Settings) -> None:
    """Drop every table and view in the three test schemas."""
    assert all(settings.db.schema_for(layer).startswith(TEST_PREFIX) for layer in LAYERS)
    with engine.begin() as conn:
        conn.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        for layer in LAYERS:
            schema = settings.db.schema_for(layer)
            found = conn.execute(
                text(
                    "SELECT table_name, table_type FROM information_schema.tables "
                    "WHERE table_schema = :s"
                ),
                {"s": schema},
            ).all()
            for name, table_type in found:
                kind = "VIEW" if table_type == "VIEW" else "TABLE"
                conn.execute(
                    text(f"DROP {kind} {quote_identifier(schema)}.{quote_identifier(name)}")
                )
        conn.execute(text("SET FOREIGN_KEY_CHECKS = 1"))


def assert_denied(engine: Engine, statement: str) -> None:
    """The server must refuse the statement for lack of privileges, not for any other reason."""
    with pytest.raises(DBAPIError) as info, engine.begin() as conn:
        conn.execute(text(statement))
    assert is_access_denied(info.value), f"{statement}: {info.value}"
