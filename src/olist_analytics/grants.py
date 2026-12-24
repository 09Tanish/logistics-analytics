"""Interpret ``SHOW GRANTS`` output for one schema (MySQL 8 and TiDB).

``SHOW GRANTS`` is used instead of ``information_schema.*_privileges`` because
TiDB 7.5 leaves ``schema_privileges`` empty, and because those views hide three
ways to gain rights: wildcard schema grants (``olist%``), single-column grants
and roles that are granted but not active in the current session.

Everything here fails closed: a line that cannot be interpreted raises
:class:`GrantError`, and doubtful schema matches count as matches.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

# Pseudo-privileges for grants that hand over somebody else's rights.
ROLE_MEMBERSHIP = "ROLE MEMBERSHIP"
PROXY = "PROXY"
ALL_PRIVILEGES = "ALL PRIVILEGES"
# Write access to the server's own grant tables: the account could edit them and
# give itself any right.
SYSTEM_SCHEMA_WRITE = "WRITE TO SYSTEM SCHEMA mysql"
SYSTEM_SCHEMA = "mysql"
_READ_ONLY = frozenset({"USAGE", "SELECT", "SHOW VIEW", "SHOW DATABASES", "PROCESS"})

# Possessive (*+): a name can be read in one way only, so a line that does not
# match fails at once instead of trying every way to split doubled backticks.
_NAME = r"`(?:[^`]|``)*+`"
# A privilege with an optional column list: "UPDATE", "UPDATE (`a`, `b`)", "UPDATE(a)".
_PRIVILEGE = rf"[A-Z][A-Z_ ]*?(?: ?\((?:[^`()]|{_NAME})*\))?"
_GRANT_RE = re.compile(
    rf"GRANT (?P<privileges>{_PRIVILEGE}(?:, ?{_PRIVILEGE})*) "
    rf"ON (?:(?:TABLE|FUNCTION|PROCEDURE) )?(?P<schema>\*|{_NAME})\.(?P<object>\*|{_NAME}) "
    r"TO (?P<rest>.+)",
    re.DOTALL,
)
_PRIVILEGE_NAME_RE = re.compile(rf"([A-Z][A-Z_ ]*?)(?: ?\((?:[^`()]|{_NAME})*\))?(?:, ?|$)")


class GrantError(RuntimeError):
    """Raised when a grant cannot be interpreted safely."""


@dataclass(frozen=True, slots=True)
class SchemaRights:
    """Rights on one schema. ``schema_wide`` leaves out table and column grants."""

    granted: frozenset[str]
    schema_wide: frozenset[str]


def schema_matches(pattern: str, schema: str) -> bool:
    r"""True if a grant's schema name covers ``schema``.

    ``_`` and ``%`` are wildcards in schema-level grants unless escaped with a
    backslash. Case is ignored, as on Windows servers.
    """
    if pattern.casefold() == schema.casefold():
        return True
    regex = ""
    i = 0
    while i < len(pattern):
        char = pattern[i]
        if char == "\\" and i + 1 < len(pattern):
            i += 1
            regex += re.escape(pattern[i])
        else:
            regex += {"%": ".*", "_": "."}.get(char, re.escape(char))
        i += 1
    return re.fullmatch(regex, schema, re.IGNORECASE | re.DOTALL) is not None


def rights_on_schema(grants: Iterable[str], schema: str) -> SchemaRights:
    """Rights that ``SHOW GRANTS`` lines give on ``schema``, at any level.

    Two rights count wherever they are granted, because they can lead to changes
    in ``schema``: writing to the ``mysql`` system schema, and EXECUTE (a stored
    routine can run with the rights of the administrator who created it).
    """
    granted: set[str] = set()
    schema_wide: set[str] = set()
    for line in grants:
        if re.match(r"GRANT [`']", line):  # GRANT `role`@`%` TO ...
            granted.add(ROLE_MEMBERSHIP)
            continue
        if line.startswith("GRANT PROXY ON "):
            granted.add(PROXY)
            continue
        match = _GRANT_RE.fullmatch(line)
        if match is None:
            # Never echo the whole line: old servers print password hashes in it.
            raise GrantError(f"Cannot interpret this grant: {line.split(' TO ')[0][:200]!r}")
        names = {name.strip() for name in _PRIVILEGE_NAME_RE.findall(match["privileges"])}
        target = None if match["schema"] == "*" else match["schema"][1:-1].replace("``", "`")
        if names - _READ_ONLY and (target is None or schema_matches(target, SYSTEM_SCHEMA)):
            granted.add(SYSTEM_SCHEMA_WRITE)
        if names & {"EXECUTE", ALL_PRIVILEGES}:
            granted.add("EXECUTE")
        if target is not None and not schema_matches(target, schema):
            continue
        if match["rest"].rstrip().endswith("WITH GRANT OPTION"):
            names.add("GRANT OPTION")
        names.discard("USAGE")  # "no privileges"
        granted |= names
        # "UPDATE (col)" covers one column only, so it never counts as schema-wide.
        if match["object"] == "*":
            schema_wide |= names
    return SchemaRights(frozenset(granted), frozenset(schema_wide))
