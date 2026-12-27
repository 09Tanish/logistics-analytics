"""Repository guard and pre-commit hook.

Secret-looking strings are assembled at runtime so this file itself never
contains a credential the guard (or a scanner) would flag.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from olist_analytics.repo_guard import (
    MAX_FILE_BYTES,
    PASSWORD_KEYS,
    candidate_files,
    check_file,
    check_files,
    local_secrets,
    main,
    staged_files,
)
from olist_analytics.schemas import ALL_TABLES, get_table

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PASSWORD_KEY = "OLIST_DB_" + "PASSWORD"
FAKE_SECRET = "Zq8" + "vLw2" + "Rt5yP0"  # not a real credential

ORDERS_HEADER = (
    b'"order_id","customer_id","order_status","order_purchase_timestamp","order_approved_at",'
    b'"order_delivered_carrier_date","order_delivered_customer_date",'
    b'"order_estimated_delivery_date"\n'
)


def _rules(path: str, content: bytes, secrets: tuple[bytes, ...] = ()) -> set[str]:
    return {f.rule for f in check_file(path, content, secrets)}


# ---------------------------------------------------------------- original data
def test_committed_synthetic_sample_passes(sample_dir: Path) -> None:
    for file in sorted(sample_dir.iterdir()):
        assert check_file(f"data/sample/{file.name}", file.read_bytes()) == [], file.name


def test_modified_sample_file_is_blocked(sample_dir: Path) -> None:
    content = (sample_dir / "olist_orders_dataset.csv").read_bytes() + b"\n"
    assert _rules("data/sample/olist_orders_dataset.csv", content) == {"original-data"}


def test_tampered_manifest_and_extra_sample_files_are_blocked(sample_dir: Path) -> None:
    manifest = json.loads((sample_dir / "SYNTHETIC_DATA_MANIFEST.json").read_bytes())
    manifest["seed"] = 7
    assert _rules("data/sample/SYNTHETIC_DATA_MANIFEST.json", json.dumps(manifest).encode()) == {
        "sample-manifest"
    }
    assert "sample-folder" in _rules("data/sample/orders_full.csv", ORDERS_HEADER)


@pytest.mark.parametrize(
    "path",
    [
        "olist_orders_dataset.csv",
        "data/raw/olist_orders_dataset.csv",
        "notebooks/scratch/olist_orders_dataset.csv",
        "data/samples/olist_orders_dataset.csv",
        "Data/Sample/olist_orders_dataset.csv",
    ],
)
def test_source_file_names_outside_sample_are_blocked(path: str) -> None:
    assert "original-data" in _rules(path, ORDERS_HEADER + b"x,y\n")


@pytest.mark.parametrize("table", ALL_TABLES, ids=lambda t: t.name)
def test_renamed_source_files_are_detected_by_header(table: object) -> None:
    from olist_analytics.schemas import TableSchema

    assert isinstance(table, TableSchema)
    plain = (",".join(table.column_names) + "\r\n1,2\r\n").encode()
    quoted = (",".join(f'"{c}"' for c in table.column_names) + "\n").encode()
    bom = b"\xef\xbb\xbf" + plain
    for content in (plain, quoted, bom):
        assert "original-data" in _rules("exports/my_copy.txt", content)


def test_original_file_in_sample_folder_is_blocked(sample_dir: Path) -> None:
    sellers = get_table("sellers")
    real_like = (",".join(f'"{c}"' for c in sellers.column_names) + "\n").encode() + (
        b'"3442f8959a84dea7ee197c632cb2df15","13023","campinas","SP"\n'
    )
    assert _rules("data/sample/olist_sellers_dataset.csv", real_like) == {"original-data"}


@pytest.mark.parametrize(
    "path",
    [
        "archive.zip",
        "data/olist.7z",
        "backup/olist.tar.gz",
        "powerbi/report.pbix",
        "backup/cache.abf",
        "data/olist.parquet",
        "olist.sqlite",
        "db/olist_raw.ibd",
    ],
)
def test_archives_and_data_files_are_blocked(path: str) -> None:
    assert "data-file" in _rules(path, b"binary")


def test_sql_dump_is_blocked_but_project_sql_passes() -> None:
    dump = b"-- MySQL dump 10.13  Distrib 8.0\nINSERT INTO orders VALUES (1);\n"
    assert "data-file" in _rules("backup/olist.sql", dump)
    schema_sql = (PROJECT_ROOT / "sql/setup/01_create_schemas.sql").read_bytes()
    assert check_file("sql/setup/01_create_schemas.sql", schema_sql) == []


# ---------------------------------------------------------------- reports
def _dq_md(label: str) -> bytes:
    return f"# Data quality report\n\n**Dataset:** {label}\n\n| a |\n".encode()


def _profile_json(label: str, synthetic: bool) -> bytes:
    return json.dumps({"dataset": label, "is_synthetic": synthetic, "tables": {}}).encode()


REAL = "original Olist data"
SYN = "SYNTHETIC sample data (not real Olist data)"


@pytest.mark.parametrize(
    "path",
    [
        "reports/data_quality_report.md",
        "docs/reports/data_quality_report.md",
        "docs/reports/data_quality_report_synthetic.md",  # real content, synthetic name
        "output/run1/data_quality_report.md",
        "notes/summary.md",  # renamed, detected by content
    ],
)
def test_real_reports_are_blocked_anywhere(path: str) -> None:
    assert "report" in _rules(path, _dq_md(REAL))


@pytest.mark.parametrize(
    "path", ["exports/profiling_report.json", "docs/reports/profiling_report_synthetic.json"]
)
def test_real_json_reports_are_blocked(path: str) -> None:
    assert "report" in _rules(path, _profile_json(REAL, False))
    # A forged SYNTHETIC label with is_synthetic false is still refused.
    assert "report" in _rules(path, _profile_json(SYN, False))


def test_kpi_reports_follow_the_same_rule() -> None:
    real, synthetic = (f"# KPI report\n\n**Dataset:** {x}\n".encode() for x in (REAL, SYN))
    committed = "docs/reports/kpi_report_synthetic.md"
    assert "report" in _rules(committed, real)
    assert "report" in _rules("notes/summary.md", real)  # renamed, detected by content
    assert "report" in _rules("exports/kpi_report.csv", b"calendar_month,orders\n")
    assert "report" in _rules("exports/report_kpis_2018.csv", b"calendar_month,orders\n")
    for label in (REAL, SYN):  # the data file of the dashboard
        content = json.dumps({"dataset": label, "kpis": {}}).encode()
        assert "report" in _rules("exports/numbers.json", content)
    assert check_file(committed, synthetic) == []


def test_synthetic_reports_only_in_docs_reports() -> None:
    assert check_file("docs/reports/data_quality_report_synthetic.md", _dq_md(SYN)) == []
    assert "report" in _rules("reports/data_quality_report_synthetic.md", _dq_md(SYN))
    for file in sorted((PROJECT_ROOT / "docs/reports").glob("**/*_synthetic*/*.png")):
        name = file.relative_to(PROJECT_ROOT).as_posix()
        assert check_file(name, file.read_bytes()) == [], name
    for file in sorted((PROJECT_ROOT / "docs/reports").glob("*.*")):
        if file.name != "eda_interactive_synthetic.html":  # git-ignored
            assert check_file(f"docs/reports/{file.name}", file.read_bytes()) == [], file.name


@pytest.mark.parametrize("title", ["# EDA report", "# EDA insights", "# Management insights"])
def test_eda_reports_follow_the_same_rule(title: str) -> None:
    real, synthetic = (f"{title}\n\n**Dataset:** {x}\n".encode() for x in (REAL, SYN))
    committed = "docs/reports/eda_report_synthetic.md"
    assert "report" in _rules(committed, real)
    assert "report" in _rules("notes/summary.md", real)
    assert check_file(committed, synthetic) == []


def test_charts_of_original_data_are_blocked() -> None:
    real, synthetic = (f"\x89PNG Olist EDA chart. Dataset: {x}".encode() for x in (REAL, SYN))
    folder = "docs/reports/eda_charts_synthetic"
    assert check_file(f"{folder}/delay.png", synthetic) == []
    assert "report" in _rules(f"{folder}/delay.png", real)
    assert "report" in _rules(f"{folder}/delay.png", b"\x89PNG without a label")
    assert "report" in _rules("docs/images/renamed.png", real)
    assert "report" in _rules("eda_interactive_original.html", real)
    assert check_file("docs/images/logo.png", b"\x89PNG another picture") == []


def test_invalid_dataset_reports_are_blocked() -> None:
    label = "INVALID dataset: synthetic files mixed or modified (not real Olist data)"
    content = f"# Dataset profiling report\n\n**Dataset:** {label}\n".encode()
    assert "report" in _rules("docs/reports/profiling_report_synthetic.md", content)


# ---------------------------------------------------------------- Power BI project
MODEL = "powerbi/olist.SemanticModel/definition"


@pytest.mark.parametrize(
    "query",
    [
        'Table.FromRows(Json.Document(Binary.Decompress(Binary.FromText("i44F", 0), 1)))',
        '#table(type table [State = text, Value = Currency.Type], {{"SP", 1}, {"RJ", 2}})',
        '#table({"State", "Value"}, {\n\t{"SP", 1},\n\t{"RJ", 2}\n})',
        'Table.FromRows({{"SP", 1}, {"RJ", 2}}, {"State", "Value"})',
        'Table.FromRecords({[State = "SP"], [State = "RJ"]})',
        'DATATABLE("State", STRING, {{"SP"}, {"RJ"}})',
    ],
)
def test_rows_inside_the_power_bi_model_are_blocked(query: str) -> None:
    assert _rules(f"{MODEL}/tables/Pasted.tmdl", f"\t\tsource = {query}\n".encode()) == {
        "data-file"
    }
    model_bim = json.dumps({"expression": query}).encode()
    assert "data-file" in _rules("other/model.bim", model_bim)


@pytest.mark.parametrize(
    "query",
    [
        '#"Warehouse table"("dim_seller")',
        "#table(type table [Schema = text, Label = text], {{Schema, Label}})",
        '#table(type table [A = text], {{Name}}), T = F(S, {{"a", "b"}, {"c", "d"}})',
        'Table.FromRecords({[Schema = Schema, Label = "x"]})',
        'Table.TransformColumnTypes(Source, {{"a", type text}, {"b", Int64.Type}})',
    ],
)
def test_queries_without_data_pass(query: str) -> None:
    content = f"\t\tsource = {query}\n".encode()
    assert check_file(f"{MODEL}/tables/Seller.tmdl", content) == []


@pytest.mark.parametrize(
    "path",
    [
        "powerbi/olist.Report/StaticResources/RegisteredResources/page.png",
        "powerbi/screenshots/Overview.JPG",
        "powerbi/export.xlsx",
        "powerbi/data.csv",
    ],
)
def test_pictures_and_exports_in_the_power_bi_folder_are_blocked(path: str) -> None:
    assert "report" in _rules(path, b"x")


@pytest.mark.parametrize(
    "line",
    [
        f"expression 'MySQL password' = \"{FAKE_SECRET}\" meta [IsParameterQuery=true]",
        f'Source = MySQL.Database(Server, Schema, [Password = "{FAKE_SECRET}"])',
        f'Source = Odbc.DataSource("driver=MySQL;uid=olist_bi;Pwd={FAKE_SECRET};")',
    ],
)
def test_passwords_in_power_bi_queries_are_blocked(line: str) -> None:
    findings = check_file(f"{MODEL}/expressions.tmdl", line.encode())
    assert [f.rule for f in findings] == ["credentials"]
    assert FAKE_SECRET not in str(findings[0])


def test_git_ignores_the_local_files_of_power_bi_desktop() -> None:
    if not _git_available(PROJECT_ROOT):
        pytest.skip("not a git checkout")
    local = [
        "powerbi/olist.SemanticModel/.pbi/cache.abf",
        "powerbi/olist.Report/.pbi/localSettings.json",
        "powerbi/olist.pbix",
        "cache.abf",
    ]
    committed = [f"{MODEL}/expressions.tmdl", "powerbi/olist.pbip", "powerbi/olist.pbit"]
    result = _git(PROJECT_ROOT, "check-ignore", "--no-index", *local, *committed)
    assert result.stdout.split() == local


# ---------------------------------------------------------------- credentials
@pytest.mark.parametrize("path", [".env", "config/.env", ".env.local", ".env.production"])
def test_env_files_are_blocked(path: str) -> None:
    assert "credentials" in _rules(path, b"OLIST_ENV=local\n")


def test_env_example_with_placeholders_passes() -> None:
    content = (PROJECT_ROOT / ".env.example").read_bytes()
    assert check_file(".env.example", content) == []


@pytest.mark.parametrize(
    "line",
    [
        f"{PASSWORD_KEY}={FAKE_SECRET}",
        f"export {PASSWORD_KEY}='{FAKE_SECRET}'",
        f"OLIST_DB_ADMIN_PASSWORD = {FAKE_SECRET}",
        f"OLIST_DB_BI_PASSWORD={FAKE_SECRET}",
        f"MYSQL_ROOT_PASSWORD: {FAKE_SECRET}",
        f"{PASSWORD_KEY}: ${{{{ '{FAKE_SECRET}' }}}}",
        f"{PASSWORD_KEY}: ${{{{ secrets.APP_PASSWORD || '{FAKE_SECRET}' }}}}",
        f"{PASSWORD_KEY}: ${{{{ secrets.APP_PASSWORD }}}}{FAKE_SECRET}",
        f"CREATE USER 'x'@'localhost' IDENTIFIED BY '{FAKE_SECRET}';",
        f"url = 'mysql+pymysql://olist_app:{FAKE_SECRET}@127.0.0.1:3306/olist'",
        "-----BEGIN RSA " + "PRIVATE KEY-----\nabc\n",
    ],
)
def test_literal_credentials_are_blocked_without_echoing_them(line: str) -> None:
    findings = check_file("docs/notes.md", line.encode())
    assert "credentials" in {f.rule for f in findings}
    assert all(FAKE_SECRET not in str(f) for f in findings)


@pytest.mark.parametrize(
    "line",
    [
        f"{PASSWORD_KEY}=",
        f"{PASSWORD_KEY}=change_me",
        f"{PASSWORD_KEY}=<the password from step 2>",
        f"{PASSWORD_KEY}=${{SECRET}}",
        f"{PASSWORD_KEY}: ${{{{ secrets.APP_PASSWORD }}}}",
        "CREATE USER 'olist_app'@'localhost' IDENTIFIED BY '<STRONG_PASSWORD>';",
    ],
)
def test_placeholders_pass(line: str) -> None:
    assert check_file("docs/notes.md", line.encode()) == []


@pytest.mark.parametrize("key", PASSWORD_KEYS)
def test_local_env_password_values_are_detected(tmp_path: Path, key: str) -> None:
    (tmp_path / ".env").write_text(f"{key}={FAKE_SECRET}\n", encoding="utf-8")
    secrets = local_secrets(tmp_path, environ={})
    assert secrets == [FAKE_SECRET.encode()]
    content = f"connect with {FAKE_SECRET} please".encode()
    findings = check_file("notebooks/try.py", content, secrets)
    assert [f.rule for f in findings] == ["credentials"]
    assert FAKE_SECRET not in str(findings[0])


@pytest.mark.parametrize("path", ["deploy/server.pem", "keys/id_rsa", "config/.my.cnf"])
def test_key_files_are_blocked(path: str) -> None:
    assert "credentials" in _rules(path, b"content")


# ---------------------------------------------------------------- local artefacts
@pytest.mark.parametrize(
    "path",
    [
        ".venv/lib/site.py",
        "src/olist_analytics/__pycache__/x.cpython-313.pyc",
        ".pytest_cache/v/cache",
        ".coverage",
        "logs/run.log",
        "pipeline.log",
        "data/processed/orders_clean.txt",
        "data/exports/summary.txt",
        "reports/notes.txt",
        "site/index.html",
        "powerbi/olist.SemanticModel/.pbi/cache.abf",
        "powerbi/olist.Report/.pbi/localSettings.json",
        "elsewhere/copy.SemanticModel/.pbi/editorSettings.json",
        "src/olist_analytics.egg-info/PKG-INFO",
    ],
)
def test_local_artefacts_are_blocked(path: str) -> None:
    assert "local-artefact" in _rules(path, b"x")


@pytest.mark.parametrize("path", ["data/raw/.gitkeep", "data/processed/.gitkeep", "logs/.gitkeep"])
def test_gitkeep_placeholders_pass(path: str) -> None:
    assert check_file(path, b"") == []


def test_large_files_are_blocked() -> None:
    assert "size" in _rules("docs/big.md", b"a" * (MAX_FILE_BYTES + 1))


# ---------------------------------------------------------------- whole repository
def _git_available(root: Path) -> bool:
    return shutil.which("git") is not None and (root / ".git").exists()


def test_working_tree_has_nothing_that_must_not_be_committed() -> None:
    """Every tracked or committable file of this checkout passes the guard."""
    if not _git_available(PROJECT_ROOT):
        pytest.skip("not a git checkout")
    findings = check_files(candidate_files(PROJECT_ROOT), local_secrets(PROJECT_ROOT))
    assert findings == [], [str(f) for f in findings]


# ---------------------------------------------------------------- pre-commit hook
def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],  # noqa: S607
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    if shutil.which("git") is None:
        pytest.skip("git not installed")
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-q").returncode == 0
    hooks = repo / ".githooks"
    hooks.mkdir()
    shutil.copy2(PROJECT_ROOT / ".githooks" / "pre-commit", hooks / "pre-commit")
    assert _git(repo, "config", "core.hooksPath", ".githooks").returncode == 0
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    return repo


@pytest.fixture
def hook_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLIST_PYTHON", sys.executable)
    src = str(PROJECT_ROOT / "src")
    monkeypatch.setenv("PYTHONPATH", src + os.pathsep + os.environ.get("PYTHONPATH", ""))


@pytest.mark.usefixtures("hook_env")
def test_hook_allows_a_clean_commit(repo: Path) -> None:
    _git(repo, "add", "README.md")
    result = _git(repo, "commit", "-q", "-m", "clean")
    assert result.returncode == 0, result.stderr


@pytest.mark.usefixtures("hook_env")
def test_hook_blocks_force_added_original_data_and_reports(repo: Path) -> None:
    (repo / ".gitignore").write_text("*.csv\nreports/\n", encoding="utf-8")
    (repo / "exports").mkdir()
    (repo / "exports" / "orders.csv").write_bytes(ORDERS_HEADER)
    (repo / "reports").mkdir()
    (repo / "reports" / "data_quality_report.md").write_bytes(_dq_md(REAL))
    _git(repo, "add", "-f", "README.md", ".gitignore", "exports/orders.csv", "reports")
    result = _git(repo, "commit", "-q", "-m", "should fail")
    assert result.returncode != 0
    assert "exports/orders.csv" in result.stderr
    assert "reports/data_quality_report.md" in result.stderr
    assert _git(repo, "rev-parse", "--verify", "HEAD").returncode != 0  # nothing committed


@pytest.mark.usefixtures("hook_env")
def test_hook_checks_staged_content_not_working_tree(repo: Path) -> None:
    notes = repo / "notes.md"
    notes.write_text(f"{PASSWORD_KEY}={FAKE_SECRET}\n", encoding="utf-8")
    _git(repo, "add", "README.md", "notes.md")
    notes.write_text("cleaned up later, but not staged\n", encoding="utf-8")
    result = _git(repo, "commit", "-q", "-m", "should fail")
    assert result.returncode != 0
    assert "notes.md" in result.stderr
    assert FAKE_SECRET not in result.stderr + result.stdout


def test_hook_fails_closed_without_python(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OLIST_PYTHON", raising=False)
    _git(repo, "add", "README.md")
    result = _git(repo, "commit", "-q", "-m", "no python")
    assert result.returncode != 0
    assert "Commit refused" in result.stderr


def test_staged_files_reads_the_index(repo: Path) -> None:
    (repo / "a.txt").write_text("staged\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    (repo / "a.txt").write_text("changed\n", encoding="utf-8")
    assert dict(staged_files(repo)) == {"a.txt": b"staged\n"}


def test_cli_paths_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if not _git_available(PROJECT_ROOT):
        pytest.skip("not a git checkout")
    monkeypatch.chdir(PROJECT_ROOT)
    assert main(["README.md", "pyproject.toml"]) == 0
