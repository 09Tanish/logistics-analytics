"""CI must stay safe and complete: workflow policy, lockfile and helper scripts."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import stat
import sys
import tomllib
from pathlib import Path
from types import ModuleType

import pymysql
import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
REPORTS = ROOT / "docs" / "reports"


def _script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "ci" / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- workflow
def test_workflow_has_no_secrets_and_only_read_access() -> None:
    assert "secrets." not in WORKFLOW
    assert "pull_request_target" not in WORKFLOW
    assert re.findall(r"^ *permissions:\n((?:  +\S.*\n)+)", WORKFLOW, re.M) == [
        "  contents: read\n"
    ]
    checkouts = WORKFLOW.count("actions/checkout@")
    assert checkouts == WORKFLOW.count("persist-credentials: false") > 0


def test_workflow_pins_actions_and_images_by_digest() -> None:
    actions = re.findall(r"uses: (\S+)", WORKFLOW)
    images = re.findall(r"image: ([^$\s]\S*)", WORKFLOW)
    assert actions
    assert all(re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", a) for a in actions), actions
    assert len(images) == 4
    assert all(re.search(r"@sha256:[0-9a-f]{64}$", i) for i in images), images


def test_workflow_cannot_skip_database_tests() -> None:
    assert 'OLIST_REQUIRE_DB_TESTS: "1"' in WORKFLOW
    assert "continue-on-error" not in WORKFLOW
    assert "|| true" not in WORKFLOW


# ---------------------------------------------------------------- lockfile
def test_locked_installs_accept_only_prebuilt_wheels() -> None:
    """Building a source archive would fetch build tools that are not pinned or hashed."""
    found = 0
    for name in (".github/workflows/ci.yml", "README.md", "scripts/windows/setup_dev.ps1"):
        for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
            if "--require-hashes" in line:
                found += 1
                assert "--only-binary=:all:" in line, f"{name}: {line.strip()}"
    assert found == 5


def _requirements(name: str) -> list[Requirement]:
    lines = (ROOT / name).read_text(encoding="utf-8").splitlines()
    return [Requirement(x) for x in lines if x.strip() and not x.startswith(("#", "-r"))]


def _as_set(requirements: list[Requirement]) -> set[tuple[str, str]]:
    return {(canonicalize_name(r.name), str(r.specifier)) for r in requirements}


def test_requirements_files_mirror_pyproject() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    runtime = [Requirement(r) for r in project["project"]["dependencies"]]
    dev = [Requirement(r) for r in project["project"]["optional-dependencies"]["dev"]]
    build = [Requirement(r) for r in project["build-system"]["requires"]]
    assert _as_set(_requirements("requirements.txt")) == _as_set(runtime)
    assert _as_set(_requirements("requirements-dev.txt")) == _as_set(dev)
    assert _as_set(_requirements("requirements.in")) == _as_set(build)


@pytest.mark.parametrize("python", ["3.11", "3.12", "3.13"])
@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_lockfile_satisfies_every_requirement(python: str, platform: str) -> None:
    text = (ROOT / "requirements.lock").read_text(encoding="utf-8")
    entries = re.split(r"\n(?=[A-Za-z0-9])", text.split("\n", 2)[2])
    env = {"python_version": python, "python_full_version": f"{python}.0", "sys_platform": platform}
    locked: dict[str, str] = {}
    for entry in entries:
        assert "--hash=sha256:" in entry, entry[:80]
        requirement = Requirement(entry.split("\\\n", 1)[0].strip())
        if requirement.marker is None or requirement.marker.evaluate(env):
            name = canonicalize_name(requirement.name)
            assert name not in locked, f"{name} is pinned twice for {python} on {platform}"
            locked[name] = next(iter(requirement.specifier)).version
    for source in ("requirements.txt", "requirements-dev.txt", "requirements.in"):
        for needed in _requirements(source):
            version = locked.get(canonicalize_name(needed.name))
            assert version is not None, f"{needed.name}: run the command in requirements.in"
            assert needed.specifier.contains(version), f"{needed} but {version} is locked"


# ---------------------------------------------------------------- scripts
def test_provisioning_refuses_servers_that_may_hold_real_data(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    script = _script("provision_database")

    def never(*args: object) -> None:
        raise AssertionError("must not connect")

    monkeypatch.setattr(script, "provision", never)
    env_file = ["--env-file", str(tmp_path / "env")]
    monkeypatch.delenv("OLIST_DISPOSABLE_DB", raising=False)
    assert script.main(["--port", "3306", *env_file]) == 1
    assert "OLIST_DISPOSABLE_DB=1" in capsys.readouterr().err
    monkeypatch.setenv("OLIST_DISPOSABLE_DB", "1")
    assert script.main(["--port", "3306", "--host", "db.example.com", *env_file]) == 1
    assert "loopback" in capsys.readouterr().err


class FakeCursor:
    """Answers the three questions that ``assert_disposable`` asks, in order."""

    def __init__(self, schemas: list[str], test_tables: list[str], accounts: list[str]) -> None:
        self.answers: list[list[tuple[str, ...]]] = [
            [(name,) for name in schemas],
            [(name,) for name in test_tables],
            [(name, "%") for name in accounts],
        ]

    def execute(self, sql: str, args: object = None) -> None: ...

    def fetchall(self) -> list[tuple[str, ...]]:
        return self.answers.pop(0)


FRESH_MYSQL = ["mysql", "information_schema", "performance_schema", "sys"]
FRESH_TIDB = ["INFORMATION_SCHEMA", "METRICS_SCHEMA", "mysql", "PERFORMANCE_SCHEMA", "sys", "test"]


@pytest.mark.parametrize("schemas", [FRESH_MYSQL, FRESH_TIDB], ids=["mysql", "tidb"])
def test_provisioning_accepts_an_unused_server(schemas: list[str]) -> None:
    _script("provision_database").assert_disposable(FakeCursor(schemas, [], []))


@pytest.mark.parametrize(
    ("extra_schemas", "test_tables", "accounts"),
    [
        (["olist_raw"], [], []),  # set up, nothing loaded yet
        (["OLIST_RAW"], [], []),
        (["logistics_raw"], [], []),  # schema names can be changed in .env
        (["shop"], [], []),  # somebody else's data
        ([], ["orders"], []),
        ([], [], ["olist_app"]),  # would keep its old password
    ],
)
def test_provisioning_refuses_a_server_in_use(
    extra_schemas: list[str], test_tables: list[str], accounts: list[str]
) -> None:
    script = _script("provision_database")
    cursor = FakeCursor([*FRESH_TIDB, *extra_schemas], test_tables, accounts)
    with pytest.raises(script.ProvisionError, match="refusing to provision"):
        script.assert_disposable(cursor)


def test_provisioning_never_changes_an_existing_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    script = _script("provision_database")
    monkeypatch.setenv("OLIST_DISPOSABLE_DB", "1")
    monkeypatch.delenv("GITHUB_ENV", raising=False)
    monkeypatch.setattr(script, "provision", lambda *args: {"KEY": "generated"})
    mine = tmp_path / ".env"
    mine.write_text("KEY=mine\n", encoding="utf-8")
    assert script.main(["--port", "3306", "--env-file", str(mine)]) == 1
    assert "already exists" in capsys.readouterr().err
    assert mine.read_text(encoding="utf-8") == "KEY=mine\n"
    with pytest.raises(FileExistsError):
        script.write_settings(mine, {"KEY": "generated"}, append=False)

    new = tmp_path / "new.env"
    assert script.main(["--port", "3306", "--env-file", str(new)]) == 0
    assert new.read_text(encoding="utf-8") == "KEY=generated\n"
    if sys.platform != "win32":  # Windows has no POSIX permission bits
        assert stat.S_IMODE(new.stat().st_mode) == 0o600

    github_env = tmp_path / "github_env"
    github_env.write_text("OTHER=kept\n", encoding="utf-8")
    monkeypatch.setenv("GITHUB_ENV", str(github_env))
    assert script.main(["--port", "3306"]) == 0
    assert github_env.read_text(encoding="utf-8") == "OTHER=kept\nKEY=generated\n"


def test_provisioning_errors_never_show_a_password(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    script = _script("provision_database")
    generated = "generated-" + "value"

    class Broken(FakeCursor):
        """Servers quote the statement in a syntax error."""

        def __enter__(self) -> Broken:
            return self

        def __exit__(self, *args: object) -> None: ...

        def execute(self, sql: str, args: object = None) -> None:
            if "IDENTIFIED BY" in sql:
                raise pymysql.err.ProgrammingError(1064, f"syntax error near '{sql}'")

        def fetchone(self) -> tuple[str]:
            return ("8.4.13",)

    class Server:
        def cursor(self) -> Broken:
            return Broken(FRESH_MYSQL, [], [])

        def close(self) -> None: ...

    monkeypatch.setenv("OLIST_DISPOSABLE_DB", "1")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(script.secrets, "token_urlsafe", lambda size: generated)
    monkeypatch.setattr(script, "wait_for_server", lambda *args: Server())
    assert script.main(["--port", "3306", "--env-file", str(tmp_path / "env")]) == 1
    output = capsys.readouterr()
    assert "Error 1064 in a set-up statement (CREATE USER ...)" in output.err
    assert generated not in output.out + output.err

    monkeypatch.setenv("GITHUB_ACTIONS", "true")  # masked before the first statement
    assert script.main(["--port", "3306", "--env-file", str(tmp_path / "env")]) == 1
    output = capsys.readouterr()
    assert output.out == f"::add-mask::{generated}\n" * 2
    assert generated not in output.err


def test_report_verification_accepts_only_the_expected_report(tmp_path: Path) -> None:
    problems = _script("verify_quality_report").problems
    assert problems(tmp_path) == [
        f"{tmp_path / 'data_quality_report_synthetic.json'} does not exist"
    ]
    for path in REPORTS.glob("data_quality_report_synthetic.*"):
        shutil.copy(path, tmp_path)
    assert problems(tmp_path) == []

    path = tmp_path / "data_quality_report_synthetic.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    dropped = report["results"].pop()
    path.write_text(json.dumps(report), encoding="utf-8")
    assert any(p.startswith("155 checks ran") for p in problems(tmp_path))

    report["results"].append(dropped | {"status": "failed"})
    path.write_text(json.dumps(report), encoding="utf-8")
    assert f"failed checks: {dropped['check_id']}" in problems(tmp_path)
