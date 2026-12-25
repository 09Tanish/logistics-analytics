"""Check the settings of the cloud job, then wait until the database answers.

    python scripts/ci/connect_cloud.py

The settings come from four secrets on GitHub, which passes a missing one on as an
empty text. So all of them are checked before anything connects, and a wrong one is
reported by the name of the secret, never with its value.

Then both accounts log in. TiDB Cloud stops a database that nobody uses and starts it
at the next login. Only this script waits for that, and it prints how long it took.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Mapping
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from olist_analytics.config import Settings, load_settings
from olist_analytics.db import error_code, make_engine
from olist_analytics.kpi_export import bi_settings

WAKE_LIMIT = 180  # seconds
PAUSE = 5
WRONG_LOGIN = 1045  # the server's error for an unknown user or a wrong password


def problems(environ: Mapping[str, str]) -> list[str]:
    """What is wrong with the secrets behind the job's settings."""
    found: list[str] = []
    if not re.fullmatch(r"([\w-]+\.)+tidbcloud\.com", environ.get("OLIST_DB_HOST", ""), re.A):
        found.append("TIDB_HOST must be exactly the host, which ends in .tidbcloud.com")
    if not re.fullmatch(r"[\w-]+\.olist_app", environ.get("OLIST_DB_USER", ""), re.A):
        found.append("TIDB_PREFIX must be exactly the part of the user name before the dot")
    app, bi = environ.get("OLIST_DB_PASSWORD", ""), environ.get("OLIST_DB_BI_PASSWORD", "")
    for secret, password in (("TIDB_APP_PASSWORD", app), ("TIDB_BI_PASSWORD", bi)):
        if not password:
            found.append(f"{secret} is missing")
        elif password != password.strip():
            found.append(f"{secret} begins or ends with a space or a line break")
    if app and app == bi:
        found.append("TIDB_APP_PASSWORD and TIDB_BI_PASSWORD must differ")
    return found


def log_in(settings: Settings) -> tuple[str, float]:
    """Log in, however long the database needs to start: its version and the seconds."""
    engine = make_engine(settings)
    start = time.monotonic()
    try:
        while True:
            try:
                with engine.connect() as conn:
                    version = str(conn.execute(text("SELECT VERSION()")).scalar_one())
                return version, time.monotonic() - start
            except OperationalError as exc:
                waited = time.monotonic() - start
                if error_code(exc) == WRONG_LOGIN or waited > WAKE_LIMIT:
                    raise
                print(f"No answer after {waited:.0f} s: {exc.orig}", flush=True)
                time.sleep(PAUSE)
    finally:
        engine.dispose()


def main() -> int:
    if found := problems(os.environ):
        for problem in found:
            print(f"::error::{problem}. See docs/CLOUD_DATABASE.md.")
        return 1
    pipeline = load_settings()
    accounts = {"TIDB_APP_PASSWORD": pipeline, "TIDB_BI_PASSWORD": bi_settings(pipeline)}
    answers: list[tuple[str, float]] = []
    for password, settings in accounts.items():
        try:
            answers.append(log_in(settings))
        except OperationalError as exc:
            hint = f"Check TIDB_PREFIX and {password}. " if error_code(exc) == WRONG_LOGIN else ""
            print(f"::error::TiDB Cloud: {exc.orig}. {hint}See docs/CLOUD_DATABASE.md.")
            return 1
    version, waited = answers[0]
    line = f"TiDB Cloud: {version}, first answer after {waited:.1f} s"
    print(line)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as handle:
            handle.write(f"{line}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
