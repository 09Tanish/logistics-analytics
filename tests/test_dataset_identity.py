"""Synthetic data is recognised by content, so it can never pass as real data."""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from sqlalchemy import Engine

from olist_analytics.config import DatabaseSettings
from olist_analytics.dataset_identity import (
    SYNTHETIC_FINGERPRINTS,
    SYNTHETIC_MANIFEST_SHA256,
    DatasetIdentityError,
    identify_dataset,
)
from olist_analytics.ingestion import IngestionError, ingest_directory, is_synthetic_dir
from olist_analytics.pipeline import main as pipeline_main
from olist_analytics.profiling import profile_directory
from olist_analytics.schemas import ALL_TABLES
from olist_analytics.synthetic import (
    DEFAULT_SEED,
    MANIFEST_NAME,
    build_manifest,
    manifest_bytes,
    render_sample,
    write_sample,
)

DB = DatabaseSettings(host="localhost", port=3306, user="u", password="unused-here")
NO_ENGINE = cast(Engine, None)  # the guards run before any database access
ORDERS = "olist_orders_dataset.csv"


def _copy(sample_dir: Path, tmp_path: Path, *, manifest: bool = True) -> Path:
    target = tmp_path / "data"
    shutil.copytree(sample_dir, target)
    if not manifest:
        (target / MANIFEST_NAME).unlink()
    return target


def _make_real_like(folder: Path) -> None:
    """Change every file's bytes (a trailing blank line), keeping valid content."""
    for table in ALL_TABLES:
        with (folder / table.file_name).open("ab") as handle:
            handle.write(b"\n")


# ---------------------------------------------------------------- fingerprints
def test_fingerprints_equal_generator_output_and_committed_sample(sample_dir: Path) -> None:
    files = render_sample(DEFAULT_SEED)
    assert {f.name: f.sha256 for f in files} == SYNTHETIC_FINGERPRINTS
    for name, sha in SYNTHETIC_FINGERPRINTS.items():
        assert hashlib.sha256((sample_dir / name).read_bytes()).hexdigest() == sha
    manifest = manifest_bytes(build_manifest(files, DEFAULT_SEED))
    assert hashlib.sha256(manifest).hexdigest() == SYNTHETIC_MANIFEST_SHA256
    assert (sample_dir / MANIFEST_NAME).read_bytes() == manifest
    assert set(SYNTHETIC_FINGERPRINTS) == {t.file_name for t in ALL_TABLES}


# ---------------------------------------------------------------- classification
def test_committed_sample_is_synthetic(sample_dir: Path) -> None:
    identity = identify_dataset(sample_dir)
    assert identity.is_synthetic
    assert identity.manifest_present
    assert identity.seed == DEFAULT_SEED


def test_copy_without_manifest_is_still_synthetic(sample_dir: Path, tmp_path: Path) -> None:
    identity = identify_dataset(_copy(sample_dir, tmp_path, manifest=False))
    assert identity.is_synthetic
    assert not identity.manifest_present
    assert "fingerprints" in identity.notes[0]


def test_unrelated_files_are_real(sample_dir: Path, tmp_path: Path) -> None:
    folder = _copy(sample_dir, tmp_path, manifest=False)
    _make_real_like(folder)
    assert identify_dataset(folder).kind == "real"


@pytest.mark.parametrize("manifest", [True, False], ids=["with-manifest", "without-manifest"])
def test_one_modified_file_is_refused(sample_dir: Path, tmp_path: Path, manifest: bool) -> None:
    folder = _copy(sample_dir, tmp_path, manifest=manifest)
    with (folder / ORDERS).open("ab") as handle:
        handle.write(b"\n")
    with pytest.raises(DatasetIdentityError, match=ORDERS):
        identify_dataset(folder)


def test_real_folder_with_one_synthetic_file_is_refused(sample_dir: Path, tmp_path: Path) -> None:
    folder = _copy(sample_dir, tmp_path, manifest=False)
    _make_real_like(folder)
    shutil.copy(sample_dir / ORDERS, folder / ORDERS)
    with pytest.raises(DatasetIdentityError, match="mixes synthetic files"):
        identify_dataset(folder)


def test_real_folder_with_a_copied_manifest_is_refused(sample_dir: Path, tmp_path: Path) -> None:
    folder = _copy(sample_dir, tmp_path)
    _make_real_like(folder)
    with pytest.raises(DatasetIdentityError, match="do not match the generator output"):
        identify_dataset(folder)


def test_incomplete_synthetic_dataset_is_refused(sample_dir: Path, tmp_path: Path) -> None:
    folder = _copy(sample_dir, tmp_path)
    (folder / ORDERS).unlink()
    with pytest.raises(DatasetIdentityError, match="incomplete"):
        identify_dataset(folder)
    (folder / MANIFEST_NAME).unlink()
    with pytest.raises(DatasetIdentityError, match="missing"):
        identify_dataset(folder)


def test_swapped_files_are_refused(sample_dir: Path, tmp_path: Path) -> None:
    folder = _copy(sample_dir, tmp_path, manifest=False)
    a, b = folder / ORDERS, folder / "olist_customers_dataset.csv"
    a_bytes, b_bytes = a.read_bytes(), b.read_bytes()
    a.write_bytes(b_bytes)
    b.write_bytes(a_bytes)
    with pytest.raises(DatasetIdentityError):
        identify_dataset(folder)


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda m: m.update(synthetic=False), "does not declare synthetic"),
        (lambda m: m.update(seed="42"), "no integer seed"),
        (lambda m: m.update(generator_version=99), "generator version"),
        (lambda m: m.update(warning="edited"), "differs from the generator"),
    ],
)
def test_tampered_manifest_is_refused(
    sample_dir: Path, tmp_path: Path, edit: object, message: str
) -> None:
    folder = _copy(sample_dir, tmp_path)
    path = folder / MANIFEST_NAME
    manifest = json.loads(path.read_text(encoding="utf-8"))
    edit(manifest)  # type: ignore[operator]
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    with pytest.raises(DatasetIdentityError, match=message):
        identify_dataset(folder)


def test_broken_manifest_is_refused(sample_dir: Path, tmp_path: Path) -> None:
    folder = _copy(sample_dir, tmp_path)
    (folder / MANIFEST_NAME).write_text("{not json", encoding="utf-8")
    with pytest.raises(DatasetIdentityError, match="Unreadable"):
        identify_dataset(folder)


def test_other_seed_with_manifest_is_synthetic_and_without_it_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "seed7"
    write_sample(folder, seed=7)
    identity = identify_dataset(folder)
    assert identity.is_synthetic
    assert identity.seed == 7
    # Without its manifest, a non-default seed cannot be fingerprinted, but the
    # seed-independent category file still matches: the folder is refused as mixed.
    (folder / MANIFEST_NAME).unlink()
    with pytest.raises(DatasetIdentityError, match="mixes synthetic files"):
        identify_dataset(folder)


# ---------------------------------------------------------------- enforcement
def test_ingestion_refuses_synthetic_unless_allowed(sample_dir: Path, tmp_path: Path) -> None:
    folder = _copy(sample_dir, tmp_path, manifest=False)
    assert is_synthetic_dir(folder)
    with pytest.raises(IngestionError, match="SYNTHETIC data; refusing"):
        ingest_directory(NO_ENGINE, DB, folder)
    with pytest.raises(IngestionError, match="SYNTHETIC data; refusing"):
        ingest_directory(NO_ENGINE, DB, sample_dir)


def test_ingestion_refuses_mixed_folders_even_when_synthetic_allowed(
    sample_dir: Path, tmp_path: Path
) -> None:
    folder = _copy(sample_dir, tmp_path, manifest=False)
    _make_real_like(folder)
    shutil.copy(sample_dir / ORDERS, folder / ORDERS)
    with pytest.raises(IngestionError, match="mixes synthetic files"):
        ingest_directory(NO_ENGINE, DB, folder, allow_synthetic=True)


def test_only_synthetic_data_may_leave_this_computer(sample_dir: Path, tmp_path: Path) -> None:
    def connect() -> None:
        raise ConnectionError("past the guard")

    engine = cast(Engine, SimpleNamespace(connect=connect))
    remote = replace(DB, host="db.example.test").with_schema_prefix("olist_test")
    folder = _copy(sample_dir, tmp_path)
    with pytest.raises(ConnectionError, match="past the guard"):
        ingest_directory(engine, remote, folder, allow_synthetic=True)
    (folder / MANIFEST_NAME).unlink()
    _make_real_like(folder)
    with pytest.raises(IngestionError, match="refusing to send it to the remote server"):
        ingest_directory(engine, remote, folder, allow_synthetic=True)
    with pytest.raises(ConnectionError, match="past the guard"):  # a server on this computer
        ingest_directory(engine, DB, folder)


@pytest.mark.parametrize("command", ["ingest", "run"])
def test_cli_refuses_manifestless_synthetic_without_prefix(
    sample_dir: Path, tmp_path: Path, command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _copy(sample_dir, tmp_path, manifest=False)
    assert pipeline_main([command, "--source", str(folder)]) == 2
    assert "SYNTHETIC" in capsys.readouterr().err


def test_cli_refuses_mixed_folder(
    sample_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _copy(sample_dir, tmp_path)
    with (folder / ORDERS).open("ab") as handle:
        handle.write(b"\n")
    assert pipeline_main(["ingest", "--source", str(folder), "--schema-prefix", "olist_test"]) == 2
    assert "Source data refused" in capsys.readouterr().err


def test_profiling_never_labels_synthetic_or_mixed_data_as_real(
    sample_dir: Path, tmp_path: Path
) -> None:
    folder = _copy(sample_dir, tmp_path, manifest=False)
    assert profile_directory(folder).is_synthetic
    with (folder / ORDERS).open("ab") as handle:
        handle.write(b"\n")
    mixed = profile_directory(folder)
    assert mixed.is_synthetic
    assert mixed.source_label.startswith("INVALID")
