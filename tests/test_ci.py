"""CI must stay safe and complete: workflow policy, lockfile and helper scripts."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import tomllib
from pathlib import Path
from types import ModuleType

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

    class Cursor:
        def execute(self, sql: str) -> None: ...

        def fetchone(self) -> tuple[int]:
            return (1,)

    with pytest.raises(script.ProvisionError, match="refusing to provision"):
        script.assert_disposable(Cursor())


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
