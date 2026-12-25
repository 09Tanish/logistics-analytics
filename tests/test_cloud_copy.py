"""The cloud job: who gets its passwords, and what it checks before it loads anything."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock
from urllib.error import HTTPError

import pymysql
import pytest
from sqlalchemy import TextClause
from sqlalchemy.exc import OperationalError

from helpers import load_ci_script
from olist_analytics.config import DatabaseSettings

connect_cloud = load_ci_script("connect_cloud")
verify_secret_access = load_ci_script("verify_secret_access")
verify_server_rules = load_ci_script("verify_server_rules")

BRANCH = "feature/phase-1-foundation"
ENVIRONMENT = "/repos/owner/project/environments/tidb-cloud"
RULES = f"{ENVIRONMENT}/deployment-branch-policies?per_page=100"


# ---------------------------------------------------------------- who gets the passwords
class GitHub(ThreadingHTTPServer):
    """Stands in for GitHub's API: ``answers`` by path, a number is an error."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Answer)
        self.answers: dict[str, Any] = {}


class _Answer(BaseHTTPRequestHandler):
    server: GitHub

    def do_GET(self) -> None:
        assert self.headers["Authorization"] == "Bearer job-token"
        answer = self.server.answers.get(self.path, 404)
        self.send_response(answer if isinstance(answer, int) else 200)
        self.end_headers()
        self.wfile.write(json.dumps(answer).encode())

    def log_message(self, *args: object) -> None: ...


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[GitHub]:
    with GitHub() as server:
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        monkeypatch.setenv("GITHUB_API_URL", f"http://localhost:{server.server_port}")
        monkeypatch.setenv("GITHUB_REPOSITORY", "owner/project")
        monkeypatch.setenv("GITHUB_TOKEN", "job-token")
        monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
        monkeypatch.setenv("REPOSITORY_SECRETS", "false")
        yield server
        server.shutdown()


def _environment(*rules: dict[str, str]) -> dict[str, Any]:
    """An environment for selected branches and tags, as GitHub's API describes it."""
    policy = {"protected_branches": False, "custom_branch_policies": True}
    return {
        ENVIRONMENT: {"name": "tidb-cloud", "deployment_branch_policy": policy},
        RULES: {"total_count": len(rules), "branch_policies": list(rules)},
    }


def _verify_access() -> int:
    code = verify_secret_access.main(["--environment", "tidb-cloud", "--branch", BRANCH])
    assert isinstance(code, int)
    return code


# GitHub's documentation shows branch rules with and without a type.
@pytest.mark.parametrize("rule", [{"name": BRANCH}, {"name": BRANCH, "type": "branch"}])
def test_the_cloud_job_starts_if_only_the_base_branch_gets_the_passwords(
    github: GitHub, tmp_path: Path, rule: dict[str, str]
) -> None:
    github.answers = _environment(rule)
    assert _verify_access() == 0
    assert (tmp_path / "output").read_text(encoding="utf-8") == "ready=true\n"


def test_without_the_environment_the_cloud_job_is_skipped(
    github: GitHub, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _verify_access() == 0
    assert (tmp_path / "output").read_text(encoding="utf-8") == "ready=false\n"
    assert "::notice::The environment tidb-cloud does not exist yet" in capsys.readouterr().out


OPEN = {"deployment_branch_policy": None}
PROTECTED = {
    "deployment_branch_policy": {"protected_branches": True, "custom_branch_policies": False}
}


@pytest.mark.parametrize(
    ("answers", "allowed"),
    [
        ({ENVIRONMENT: OPEN}, "every branch"),
        ({ENVIRONMENT: PROTECTED}, "every protected branch"),  # all of them if none is protected
        (_environment(), "nobody"),
        (_environment({"name": "feature/*"}), "the branch feature/*"),
        (_environment({"name": BRANCH, "type": "tag"}), f"the tag {BRANCH}"),
        (
            _environment({"name": BRANCH}, {"name": "cloud/**", "type": "branch"}),
            f"the branch {BRANCH}, the branch cloud/**",
        ),
    ],
)
def test_passwords_for_anything_else_stop_everything(
    github: GitHub,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    answers: dict[str, Any],
    allowed: str,
) -> None:
    github.answers = answers
    assert _verify_access() == 1
    assert f"Now it is: {allowed}. See docs/CLOUD_DATABASE.md." in capsys.readouterr().out
    assert not (tmp_path / "output").exists()


def test_a_password_for_the_whole_repository_stops_everything(
    github: GitHub,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    github.answers = _environment({"name": BRANCH})
    monkeypatch.setenv("REPOSITORY_SECRETS", "true")
    assert _verify_access() == 1
    assert "stored for the whole repository" in capsys.readouterr().out
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize("path", [ENVIRONMENT, RULES])
def test_no_answer_from_github_is_not_a_missing_environment(
    github: GitHub, tmp_path: Path, path: str
) -> None:
    github.answers = _environment({"name": BRANCH}) | {path: 403}
    with pytest.raises(HTTPError, match="403"):
        _verify_access()
    assert not (tmp_path / "output").exists()


# ---------------------------------------------------------------- settings and first login
APP, BI = "synthetic-app-Password-1", "synthetic-bi-Password-2"
GOOD = {
    "OLIST_DB_HOST": "gateway01.eu-central-1.prod.aws.tidbcloud.com",
    "OLIST_DB_USER": "3pTAoNNegb47Uc8.olist_app",
    "OLIST_DB_BI_USER": "3pTAoNNegb47Uc8.olist_bi",
    "OLIST_DB_PASSWORD": APP,
    "OLIST_DB_BI_PASSWORD": BI,
}


@pytest.mark.parametrize(
    ("change", "reported"),
    [
        ({}, []),
        ({"OLIST_DB_HOST": ""}, ["TIDB_HOST"]),
        ({"OLIST_DB_HOST": "db.example.com"}, ["TIDB_HOST"]),
        ({"OLIST_DB_HOST": "tidbcloud.com.example.com"}, ["TIDB_HOST"]),
        ({"OLIST_DB_HOST": "x-tidbcloud.com"}, ["TIDB_HOST"]),
        ({"OLIST_DB_HOST": f"{GOOD['OLIST_DB_HOST']}\n"}, ["TIDB_HOST"]),
        ({"OLIST_DB_USER": ".olist_app"}, ["TIDB_PREFIX"]),
        ({"OLIST_DB_USER": "3pTAoNNegb47Uc8.root.olist_app"}, ["TIDB_PREFIX"]),
        ({"OLIST_DB_USER": "<PREFIX>.olist_app"}, ["TIDB_PREFIX"]),
        ({"OLIST_DB_PASSWORD": ""}, ["TIDB_APP_PASSWORD"]),
        ({"OLIST_DB_BI_PASSWORD": ""}, ["TIDB_BI_PASSWORD"]),
        ({"OLIST_DB_PASSWORD": f"{APP}\n"}, ["TIDB_APP_PASSWORD"]),
        ({"OLIST_DB_BI_PASSWORD": f" {BI}"}, ["TIDB_BI_PASSWORD"]),
        ({"OLIST_DB_BI_PASSWORD": APP}, ["TIDB_APP_PASSWORD"]),
        (dict.fromkeys(GOOD, ""), ["TIDB_HOST", "TIDB_PREFIX", "TIDB_APP_", "TIDB_BI_"]),
    ],
)
def test_a_wrong_secret_is_reported_by_its_name_only(
    change: dict[str, str], reported: list[str]
) -> None:
    environ = GOOD | change
    found = connect_cloud.problems(environ)
    assert len(found) == len(reported)
    for problem, name in zip(found, reported, strict=True):
        assert problem.startswith(name)
        assert all(value not in problem for value in environ.values() if value.strip())


class Server:
    """An engine whose server refuses some logins before it answers."""

    def __init__(self, *errors: tuple[int, str]) -> None:
        self.errors = list(errors)

    def connect(self) -> MagicMock:
        if self.errors:
            raise OperationalError("", None, pymysql.err.OperationalError(*self.errors.pop(0)))
        connection = MagicMock()
        answer = connection.__enter__.return_value.execute.return_value
        answer.scalar_one.return_value = "8.0.11-TiDB-v8.5.3-serverless"
        return connection

    def dispose(self) -> None: ...


ASLEEP = (2003, "Can't connect to MySQL server (timed out)")
WRONG_LOGIN = (1045, "Access denied for user '3pTAoNNegb47Uc8.olist_bi'")


def _connect(monkeypatch: pytest.MonkeyPatch, *servers: Server) -> int:
    for name, value in GOOD.items():
        monkeypatch.setenv(name, value)
    waiting = list(servers)
    monkeypatch.setattr(connect_cloud, "make_engine", lambda settings: waiting.pop(0))
    monkeypatch.setattr(connect_cloud, "PAUSE", 0)
    code = connect_cloud.main()
    assert isinstance(code, int)
    return code


def test_the_first_login_waits_until_the_database_has_started(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    assert _connect(monkeypatch, Server(ASLEEP, ASLEEP), Server()) == 0
    output = capsys.readouterr().out
    assert output.count("No answer after 0 s: (2003, ") == 2
    summary = (tmp_path / "summary").read_text(encoding="utf-8")
    assert summary == "TiDB Cloud: 8.0.11-TiDB-v8.5.3-serverless, first answer after 0.0 s\n"
    assert output.endswith(summary)


def test_a_database_that_does_not_start_fails_the_job(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(connect_cloud, "WAKE_LIMIT", -1)
    assert _connect(monkeypatch, Server(ASLEEP)) == 1
    assert "::error::TiDB Cloud: (2003, " in capsys.readouterr().out


def test_a_wrong_password_is_reported_at_once(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _connect(monkeypatch, Server(), Server(WRONG_LOGIN)) == 1
    output = capsys.readouterr().out
    assert "No answer" not in output
    assert "olist_bi" in output
    assert "Check TIDB_PREFIX and TIDB_BI_PASSWORD." in output
    assert APP not in output
    assert BI not in output


def test_with_a_wrong_secret_nothing_connects(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in GOOD:
        monkeypatch.setenv(name, "")
    monkeypatch.delattr(connect_cloud, "make_engine")
    assert connect_cloud.main() == 1
    assert capsys.readouterr().out.count("::error::TIDB_") == 4


# ---------------------------------------------------------------- numbers of the run logs
@pytest.mark.parametrize(
    ("version", "option", "found"),
    [
        ("8.0.11-TiDB-v8.5.3", "/*T![auto_id_cache] AUTO_ID_CACHE=1 */ ", 0),
        ("8.0.11-TiDB-v8.5.3", "/*T![auto_id_cache] AUTO_ID_CACHE=100 */ ", 1),
        ("8.0.11-TiDB-v8.5.3", "", 1),
        ("8.4.13", "", 0),  # MySQL has neither the option nor the problem
    ],
)
def test_a_run_log_whose_numbers_may_go_back_is_found(
    version: str, option: str, found: int
) -> None:
    """The databases in CI are single servers, which always count upwards."""

    def execute(statement: TextClause) -> MagicMock:
        table = str(statement).removeprefix("SHOW CREATE TABLE ")
        rest = option if "dq_run_log" in table else "/*T![auto_id_cache] AUTO_ID_CACHE=1 */ "
        definition = f"CREATE TABLE {table} (...) ENGINE=InnoDB {rest}COMMENT='...'"
        return MagicMock(scalar_one=lambda: version, one=lambda: (table, definition))

    engine = MagicMock()
    engine.connect.return_value.__enter__.return_value.execute = execute
    db = DatabaseSettings(host="localhost", port=4000, user="olist_app", password="")
    problems = verify_server_rules.numbering_problems(engine, db)
    assert len(problems) == found
    assert all("dq_run_log lacks AUTO_ID_CACHE = 1" in problem for problem in problems)
