"""Numbers and tables as Markdown text."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

import pandas as pd

MISSING = "-"


def _known(value: Any) -> bool:
    return value is not None and not pd.isna(value)


def number(value: Any, digits: int = 0) -> str:
    """``1,234.5``; a hyphen if there is no value."""
    if not _known(value):
        return MISSING
    shown = f"{float(value):,.{digits}f}"
    return shown[1:] if shown.startswith("-") and not shown.strip("-0.,") else shown


def money(value: Any) -> str:
    return f"R$ {number(value, 2)}" if _known(value) else MISSING


def big_money(value: Any) -> str:
    return f"R$ {number(value)}" if _known(value) else MISSING


def percent(share: Any, digits: int = 1) -> str:
    """A share from 0 to 1 as per cent."""
    return f"{number(100 * share, digits)}%" if _known(share) else MISSING


def points(value: Any) -> str:
    """A value that is already in per cent."""
    return f"{number(value, 1)}%" if _known(value) else MISSING


def days(value: Any) -> str:
    return f"{number(value, 1)} days" if _known(value) else MISSING


def p_value(value: Any) -> str:
    if not _known(value):
        return MISSING
    return "< 0.001" if value < 0.001 else f"{value:.3f}"


def plural(count: int, one: str, many: str | None = None) -> str:
    return f"{number(count)} {one if count == 1 else many or one + 's'}"


def join(names: Iterable[str]) -> str:
    """``a, b and c``"""
    listed = [str(name) for name in names]
    return " and ".join([", ".join(listed[:-1]), listed[-1]] if len(listed) > 1 else listed)


def cell(value: Any) -> str:
    """Text that cannot break a table."""
    return str(value).replace("|", "\\|").replace("\n", " ")


def table(
    frame: pd.DataFrame, columns: Mapping[str, tuple[str, Callable[[Any], str] | None]]
) -> list[str]:
    """Markdown table. ``columns``: name in the frame -> heading and format (None = text)."""
    return rows(
        [heading for heading, _ in columns.values()],
        [
            [show(row[name]) if show else cell(row[name]) for name, (_, show) in columns.items()]
            for _, row in frame.iterrows()
        ],
        right=[show is not None for _, show in columns.values()],
    )


def rows(
    headings: Sequence[str], body: Sequence[Sequence[str]], right: Sequence[bool] | None = None
) -> list[str]:
    align = right or [False] * len(headings)
    return [
        "| " + " | ".join(headings) + " |",
        "|" + "|".join("---:" if flag else "---" for flag in align) + "|",
        *("| " + " | ".join(line) + " |" for line in body),
    ]
