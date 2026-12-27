"""Repository guard: keep original data, real reports and secrets out of Git.

    olist-check-repo --staged        check what is staged for the next commit
    olist-check-repo --all           check every file Git tracks or could add
    olist-check-repo PATH [PATH...]  check specific files on disk

It runs as the pre-commit hook in ``.githooks/pre-commit`` (enable once with
``git config core.hooksPath .githooks``) and in the test suite, so it does
not rely on ``.gitignore``: files added with ``git add -f``, renamed, copied
to another folder or written to another output directory are inspected by
**content** as well as by name.

Blocked:

* **original Olist data**: any file named like a source file, or any file whose
  first line is the header of a source file, unless it is the committed
  synthetic sample in ``data/sample`` with its exact SHA-256 fingerprint;
  archives, Power BI ``.pbix`` and ``.abf`` files, database files and SQL dumps;
* **data in the Power BI project**: rows written into a query or a calculated table
  of the model, and pictures, PDFs and exported tables anywhere in ``powerbi/``.
  Values picked in a filter or typed into a text box are not recognised;
* **real-data reports**: profiling, data-quality, KPI, EDA and management reports, and the
  data file of the dashboard, anywhere except
  ``docs/reports/*_synthetic.{md,json}``, and charts of ``olist-eda`` anywhere except
  ``docs/reports/eda_charts_synthetic``, and there only when the content is
  labelled SYNTHETIC;
* **credentials**: ``.env`` files (except ``.env.example``), key files,
  private keys, non-placeholder ``OLIST_DB_*PASSWORD=`` or ``IDENTIFIED BY``
  values, passwords in database URLs or in Power BI queries, and the actual
  password values of the local ``.env``;
* **local artefacts**: virtual environments, caches, coverage files, logs, the
  built dashboard (``site/``), Power BI's ``.pbi/`` folders (settings and the imported
  data), ``reports/`` and the local data folders;
* files larger than 5 MB.

Findings never print a secret value. Exit code 0: clean, 1: blocked,
2: the guard itself could not run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from olist_analytics.dataset_identity import SYNTHETIC_FINGERPRINTS, SYNTHETIC_MANIFEST_SHA256
from olist_analytics.schemas import ALL_TABLES
from olist_analytics.synthetic import MANIFEST_NAME

MAX_FILE_BYTES = 5 * 1024 * 1024
SAMPLE_DIR = "data/sample"
SAMPLE_ALLOWED = frozenset({"README.md", MANIFEST_NAME, *SYNTHETIC_FINGERPRINTS})
REPORT_DIR = "docs/reports"
SYNTHETIC_LABEL = "SYNTHETIC"
PASSWORD_KEYS = ("OLIST_DB_PASSWORD", "OLIST_DB_ADMIN_PASSWORD", "OLIST_DB_BI_PASSWORD")
PLACEHOLDERS = frozenset({"", "change_me", "changeme", "password", "xxx", "***", "********"})

SOURCE_FILE_NAMES = frozenset(t.file_name for t in ALL_TABLES)
# Header line of every source file (quotes and BOM removed), for content detection.
SOURCE_HEADERS = frozenset(",".join(t.column_names) for t in ALL_TABLES)

DATA_EXTENSIONS = (
    ".zip", ".7z", ".rar", ".gz", ".tgz", ".bz2", ".xz", ".tar",
    ".pbix", ".abf", ".parquet", ".feather", ".arrow", ".sqlite", ".sqlite3", ".db",
    ".ibd", ".frm", ".myd", ".myi", ".dump", ".bak", ".pkl", ".pickle", ".h5",
)  # fmt: skip
KEY_FILE_NAMES = frozenset({"id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "my.cnf", ".my.cnf"})
KEY_EXTENSIONS = (".pem", ".key", ".p12", ".pfx", ".mylogin.cnf", ".keystore", ".jks")
ARTEFACT_DIRS = frozenset(
    {
        ".venv", "venv", "env", "__pycache__", ".pytest_cache", ".mypy_cache",
        ".ruff_cache", "htmlcov", ".ipynb_checkpoints", ".eggs", "build", "dist",
        "site", ".pbi",
    }
)  # fmt: skip
LOCAL_DATA_DIRS = ("data/raw/", "data/processed/", "data/exports/", "logs/", "reports/")
REPORT_TITLES = (
    b"# Data quality report",
    b"# Dataset profiling report",
    b"# KPI report",
    b"# EDA report",
    b"# EDA insights",
    b"# Management insights",
)
# olist-eda writes this mark and the label of the data into every chart file.
CHART_DIR = "docs/reports/eda_charts_synthetic"
CHART_MARK = b"Olist EDA chart. Dataset: "
CHART_EXTENSIONS = (".png", ".html")
POWERBI_DIR = "powerbi/"
POWERBI_EXPORT_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg", ".pdf", ".pptx",
    ".csv", ".tsv", ".xls", ".xlsx",
)  # fmt: skip
POWERBI_MODEL_EXTENSIONS = (".tmdl", ".bim", ".pq")
REPORT_NAME_RE = re.compile(
    r"(profil|data_quality|dq|kpi)[\w.-]*report|report[\w.-]*(profil|quality|kpi)"
)

_PRIVATE_KEY_RE = re.compile(rb"-----BEGIN (?:[A-Z]+ )*PRIVATE" + rb" KEY-----")
_ENV_PASSWORD_RE = re.compile(
    rb"^\s*(?:export\s+)?(OLIST_DB_(?:ADMIN_|BI_)?PASSWORD|MYSQL_(?:ROOT_)?PASSWORD)\s*[=:]\s*(.*)$",
    re.MULTILINE,
)
_IDENTIFIED_RE = re.compile(rb"IDENTIFIED\s+(?:WITH\s+\S+\s+)?BY\s+'([^']*)'", re.IGNORECASE)
_URL_PASSWORD_RE = re.compile(rb"mysql(?:\+\w+)?://[^:/\s@]+:([^@\s/]+)@", re.IGNORECASE)

# Rows typed into a model: "Enter data" of Power BI Desktop (compressed), DATATABLE in DAX,
# and M tables with two or more rows. One row is allowed: it can hold a label or a setting.
_INLINE_ROWS_RE = re.compile(
    rb"Binary\.(?:FromText|Decompress)\b|(?i:\bDATATABLE)\s*\("
    rb"|#table\s*\((?:[^{}()]|\{[^{}]*\})*,\s*\{\s*\{[^{}]*\}\s*,\s*\{"
    rb"|Table\.From(?:Rows|Records)\s*\(\s*\{\s*[\[{][^\]}]{0,2000}[\]}]\s*,\s*[\[{]"
)
# Password = "x" in options, Pwd=x in a connection string, a password parameter with a value.
_QUERY_PASSWORD_RE = re.compile(
    rb"(?:password|passwd|pwd)\b['\"\]]*\s*=\s*\\?\"?([^\"\\;,\]\s]+)", re.IGNORECASE
)


@dataclass(frozen=True, slots=True)
class Finding:
    """One reason a file must not be committed."""

    path: str
    rule: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}: [{self.rule}] {self.message}"


def _is_placeholder(value: bytes) -> bool:
    text = value.decode("utf-8", "replace").strip().strip("'\"").strip()
    if text.lower() in PLACEHOLDERS:
        return True
    # <placeholder>, ${VAR} / $VAR, %VAR%, {name} format fields and the name of a secret on
    # GitHub are not literals.
    pattern = (
        r"<[^<>]*>|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|%[A-Z_]+%|\{[A-Za-z_][A-Za-z0-9_]*\}"
        r"|\$\{\{ secrets\.[A-Z_]+ \}\}"
    )
    return bool(re.fullmatch(pattern, text))


def _first_line(content: bytes) -> str:
    line = content.split(b"\n", 1)[0].rstrip(b"\r")
    if line.startswith(b"\xef\xbb\xbf"):
        line = line[3:]
    return line.decode("utf-8", errors="replace").replace('"', "").strip()


def _check_data(path: PurePosixPath, content: bytes) -> Iterator[Finding]:
    p, name = str(path), path.name
    lowered = name.lower()
    if lowered.endswith(DATA_EXTENSIONS) or lowered.endswith(".pbix"):
        yield Finding(p, "data-file", "archives, Power BI files and database files may embed data")
        return
    in_sample = str(path.parent) == SAMPLE_DIR
    looks_like_source = name in SOURCE_FILE_NAMES or _first_line(content) in SOURCE_HEADERS
    if in_sample:
        if name not in SAMPLE_ALLOWED:
            yield Finding(p, "sample-folder", "unexpected file in the synthetic sample folder")
        elif name == MANIFEST_NAME:
            if hashlib.sha256(content).hexdigest() != SYNTHETIC_MANIFEST_SHA256:
                yield Finding(p, "sample-manifest", "synthetic manifest differs from the generator")
        elif (
            name in SYNTHETIC_FINGERPRINTS
            and hashlib.sha256(content).hexdigest() != SYNTHETIC_FINGERPRINTS[name]
        ):
            yield Finding(
                p,
                "original-data",
                "does not match the synthetic sample fingerprint: possibly ORIGINAL Olist "
                "data (regenerate with olist-generate-sample)",
            )
        return
    if looks_like_source:
        yield Finding(
            p,
            "original-data",
            "Olist source file (by name or header) outside data/sample: the original dataset "
            "must stay local",
        )
    elif lowered.endswith(".sql") and (
        b"-- MySQL dump" in content[:4096] or b"-- Dump completed" in content[-4096:]
    ):
        yield Finding(p, "data-file", "SQL dump files may contain the dataset")


def _report_label(path: PurePosixPath, content: bytes) -> str | None:
    """The dataset label of a generated report, or None if it is not a report."""
    if path.suffix == ".md" and content.lstrip().startswith(REPORT_TITLES):
        match = re.search(rb"^\*\*Dataset:\*\*\s*(.+)$", content, re.MULTILINE)
        return match.group(1).decode("utf-8", "replace") if match else ""
    if path.suffix == ".json" and b'"dataset"' in content[:512]:
        try:
            data = json.loads(content)
        except ValueError:
            return None
        if (
            isinstance(data, dict)
            and "dataset" in data
            and {"summary", "tables", "kpis"} & set(data)
        ):
            label = str(data["dataset"])
            if data.get("is_synthetic") is False:
                return f"{label} (is_synthetic false)"
            return label
    return None


def _check_report(path: PurePosixPath, content: bytes) -> Iterator[Finding]:
    p = str(path)
    label = _report_label(path, content)
    named_like_report = bool(REPORT_NAME_RE.search(path.name.lower())) and path.suffix in (
        ".md",
        ".json",
        ".html",
        ".csv",
    )
    if label is None and not named_like_report:
        return
    allowed_place = str(path.parent) == REPORT_DIR and path.stem.endswith("_synthetic")
    synthetic = label is not None and label.startswith(SYNTHETIC_LABEL) and "false" not in label
    if not allowed_place:
        yield Finding(
            p,
            "report",
            "generated report outside docs/reports/*_synthetic.*: reports may describe the "
            "real dataset and stay local",
        )
    elif not synthetic:
        yield Finding(p, "report", "report in docs/reports is not labelled SYNTHETIC")


def _check_chart(path: PurePosixPath, content: bytes) -> Iterator[Finding]:
    """Charts of real data stay local, like reports. Pictures cannot be read, their mark can."""
    p = str(path)
    if path.suffix.lower() not in CHART_EXTENSIONS:
        return
    in_place = str(path.parent) == CHART_DIR
    _, mark, label = content.partition(CHART_MARK)
    if (mark or path.name.startswith("eda_")) and not in_place:
        yield Finding(p, "report", f"chart of olist-eda outside {CHART_DIR}")
    elif in_place and not label.startswith(SYNTHETIC_LABEL.encode()):
        yield Finding(p, "report", f"chart in {CHART_DIR} is not labelled SYNTHETIC")


def _check_powerbi(path: PurePosixPath, content: bytes) -> Iterator[Finding]:
    """A Power BI project is text, but data can still be typed or pasted into it."""
    p, lowered = str(path), path.name.lower()
    if p.lower().startswith(POWERBI_DIR) and lowered.endswith(POWERBI_EXPORT_EXTENSIONS):
        yield Finding(p, "report", "picture or export in powerbi/: it may show the original data")
    if lowered.endswith(POWERBI_MODEL_EXTENSIONS):
        # model.bim is JSON: its line breaks and tabs are written as \n and \t.
        if _INLINE_ROWS_RE.search(re.sub(rb"\\[nrt]", b" ", content)):
            yield Finding(p, "data-file", "rows of data inside the Power BI model")
        for match in _QUERY_PASSWORD_RE.finditer(content):
            if not _is_placeholder(match.group(1)):
                yield Finding(p, "credentials", "password in a Power BI query or parameter")


def _check_credentials(
    path: PurePosixPath, content: bytes, local_secrets: Sequence[bytes]
) -> Iterator[Finding]:
    p, name = str(path), path.name
    lowered = name.lower()
    if (lowered == ".env" or lowered.startswith(".env.")) and lowered != ".env.example":
        yield Finding(p, "credentials", ".env files hold credentials and stay local")
    if lowered in KEY_FILE_NAMES or lowered.endswith(KEY_EXTENSIONS):
        yield Finding(p, "credentials", "key or client configuration file")
    if _PRIVATE_KEY_RE.search(content):
        yield Finding(p, "credentials", "contains a private key")
    for match in _ENV_PASSWORD_RE.finditer(content):
        value = match.group(2).split(b"#", 1)[0]
        if not _is_placeholder(value):
            key = match.group(1).decode()
            yield Finding(p, "credentials", f"{key} has a real-looking value")
    for match in _IDENTIFIED_RE.finditer(content):
        if not _is_placeholder(match.group(1)):
            yield Finding(p, "credentials", "IDENTIFIED BY with a literal password")
    for match in _URL_PASSWORD_RE.finditer(content):
        if not _is_placeholder(match.group(1)):
            yield Finding(p, "credentials", "database URL with an embedded password")
    if any(secret in content for secret in local_secrets):
        yield Finding(p, "credentials", "contains a password from the local .env")


def _check_artefact(path: PurePosixPath) -> Iterator[Finding]:
    p = str(path)
    if any(part in ARTEFACT_DIRS or part.endswith(".egg-info") for part in path.parts[:-1]):
        yield Finding(p, "local-artefact", "virtual environment, cache or build output")
    elif path.suffix in (".pyc", ".pyo", ".log") or path.name.startswith(".coverage"):
        yield Finding(p, "local-artefact", "compiled file, coverage data or log")
    elif p.startswith(LOCAL_DATA_DIRS) and path.name != ".gitkeep":
        yield Finding(p, "local-artefact", "local data, log or report folder (keep only .gitkeep)")


def check_file(path: str, content: bytes, local_secrets: Sequence[bytes] = ()) -> list[Finding]:
    """All findings for one repository-relative ``path`` with its ``content``."""
    posix = PurePosixPath(path.replace("\\", "/"))
    findings: list[Finding] = []
    if len(content) > MAX_FILE_BYTES:
        findings.append(
            Finding(str(posix), "size", f"{len(content):,} bytes exceeds the 5 MB limit")
        )
    findings += _check_artefact(posix)
    findings += _check_data(posix, content)
    findings += _check_report(posix, content)
    findings += _check_chart(posix, content)
    findings += _check_powerbi(posix, content)
    findings += _check_credentials(posix, content, local_secrets)
    return findings


def local_secrets(root: Path, environ: dict[str, str] | None = None) -> list[bytes]:
    """Password values from the local ``.env`` and environment (never printed)."""
    from dotenv import dotenv_values

    values: dict[str, str | None] = {}
    env_file = root / ".env"
    if env_file.is_file():
        values.update(dotenv_values(env_file))
    values.update(os.environ if environ is None else environ)
    secrets = []
    for key in PASSWORD_KEYS:
        value = values.get(key) or ""
        if len(value) >= 6 and not _is_placeholder(value.encode()):
            secrets.append(value.encode())
    return secrets


def _git(root: Path, *args: str) -> bytes:
    return subprocess.run(  # noqa: S603 - fixed git arguments, no shell
        ["git", *args],  # noqa: S607
        cwd=root,
        check=True,
        capture_output=True,
    ).stdout


def staged_files(root: Path) -> Iterator[tuple[str, bytes]]:
    """Added, copied, modified or renamed files in the index, with their staged content."""
    names = _git(root, "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
    for raw_name in filter(None, names.split(b"\0")):
        name = raw_name.decode("utf-8", "surrogateescape")
        yield name, _git(root, "cat-file", "blob", f":{name}")


def candidate_files(root: Path) -> Iterator[tuple[str, bytes]]:
    """Tracked files plus untracked files that ``.gitignore`` does not hide."""
    names = _git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    for raw_name in sorted(set(filter(None, names.split(b"\0")))):
        name = raw_name.decode("utf-8", "surrogateescape")
        file = root / name
        if file.is_file():
            yield name, file.read_bytes()


def check_files(files: Iterable[tuple[str, bytes]], secrets: Sequence[bytes] = ()) -> list[Finding]:
    return [finding for path, content in files for finding in check_file(path, content, secrets)]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="olist-check-repo",
        description="Block original data, real reports, credentials and local artefacts.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--staged", action="store_true", help="Check the staged files (default).")
    mode.add_argument(
        "--all", action="store_true", help="Check tracked and committable untracked files."
    )
    parser.add_argument("paths", nargs="*", type=Path, help="Check these files instead.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        root = Path(_git(Path.cwd(), "rev-parse", "--show-toplevel").decode().strip())
        secrets = local_secrets(root)
        if args.paths:
            files: Iterable[tuple[str, bytes]] = (
                (os.path.relpath(p.resolve(), root), p.read_bytes()) for p in args.paths
            )
        elif args.all:
            files = candidate_files(root)
        else:
            files = staged_files(root)
        findings = check_files(files, secrets)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"olist-check-repo: could not run: {exc}", file=sys.stderr)
        return 2
    if findings:
        print("BLOCKED: these files must not be committed:", file=sys.stderr)
        for finding in findings:
            print(f"  {finding}", file=sys.stderr)
        print(
            "See README.md, 'Data and security policy'. Unstage with: git restore --staged <file>",
            file=sys.stderr,
        )
        return 1
    print("olist-check-repo: OK (no original data, real reports, credentials or artefacts).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
