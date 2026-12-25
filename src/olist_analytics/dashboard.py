"""Build the KPI dashboard: one self-contained web page and its data file.

    olist-dashboard [--output DIR]

Always shows the SYNTHETIC sample: it reads only the ``olist_test_*`` schemas,
and stops unless their latest run is synthetic and passed the data-quality
checks (see :mod:`olist_analytics.kpi_export`). Then it writes to DIR
(default ``site``, which Git ignores):

* ``kpis.json``   the KPIs of every range of months, the orders behind them, the run
  time and the check results
* ``index.html``  the page in ``dashboard/`` with its style, script and the same
  data inside, so that it also opens straight from disk

If anything goes wrong, files from an earlier run stay as they are.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from base64 import b64encode
from dataclasses import replace
from pathlib import Path

from sqlalchemy.exc import DBAPIError

from olist_analytics.admin import TEST_PREFIX
from olist_analytics.config import ConfigError, load_settings
from olist_analytics.db import is_not_found, make_engine
from olist_analytics.kpi_export import LOAD_SAMPLE, ExportError, bi_settings, export_kpis

# The page has one script: these files in this order.
SCRIPTS = ("format", "elements", "data", "charts", "tables", "details", "app")


def build_page(source: Path, data: str) -> str:
    """The template in ``source`` with its style, its scripts and ``data`` (JSON) put in.

    The Content Security Policy names the hashes of this style and script, so a
    browser runs nothing else, and it forbids loading anything.
    """
    style, template = (
        (source / name).read_text(encoding="utf-8") for name in ("style.css", "index.html")
    )
    script = "\n".join((source / f"{name}.js").read_text(encoding="utf-8") for name in SCRIPTS)
    parts = {
        "style": style,
        "style_hash": _csp_hash(style),
        "script": script,
        "script_hash": _csp_hash(script),
        # In JSON "<" only occurs inside text, where it could end the script element.
        "data": data.replace("<", "\\u003c"),
    }
    return re.sub(r"\{\{(\w+)\}\}", lambda match: parts[match[1]], template)


def _csp_hash(content: str) -> str:
    return f"sha256-{b64encode(hashlib.sha256(content.encode()).digest()).decode()}"


def write_files(folder: Path, files: dict[str, str]) -> None:
    """Write all files, or leave the existing ones as they are if one cannot be written."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (folder / f"{name}.new").write_text(content, encoding="utf-8", newline="\n")
    for name in files:
        (folder / f"{name}.new").replace(folder / name)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="olist-dashboard", description="Build the KPI dashboard of the SYNTHETIC sample."
    )
    parser.add_argument("--output", type=Path, help="Folder for the page (default: site).")
    args = parser.parse_args(argv)
    try:
        settings = load_settings()
        settings = replace(settings, db=settings.db.with_schema_prefix(TEST_PREFIX))
        pipeline, bi = make_engine(settings), make_engine(bi_settings(settings))
        try:
            export = export_kpis(pipeline, bi, settings.db, settings.project_root)
        finally:
            pipeline.dispose()
            bi.dispose()
        data = json.dumps(export, separators=(",", ":")) + "\n"
        page = build_page(settings.project_root / "dashboard", data)
        folder: Path = args.output or settings.project_root / "site"
        write_files(folder, {"kpis.json": data, "index.html": page})
    except DBAPIError as exc:
        hint = f" {LOAD_SAMPLE}" if is_not_found(exc) else ""
        print(f"olist-dashboard: database error: {exc.orig}{hint}", file=sys.stderr)
        return 1
    except (ConfigError, ExportError, OSError) as exc:
        print(f"olist-dashboard: {exc}", file=sys.stderr)
        return 1
    checks = export["checks"]
    print(
        f"Dashboard of the SYNTHETIC sample: {folder / 'index.html'} "
        f"({checks['total']} checks, 0 failed, {checks['warnings']} warnings)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
