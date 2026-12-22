"""Decide whether a folder of Olist CSV files is real or SYNTHETIC data.

The manifest file alone is not trusted: it can be lost when files are copied.
Synthetic files are recognised by their **content**, using the SHA-256
fingerprints of the deterministic generator output (:mod:`olist_analytics.synthetic`
is byte-for-byte reproducible for a given seed and generator version).

Rules for a folder holding the nine source files:

* **Manifest present.** The folder claims to be synthetic. The manifest must be
  well formed, and every file must exist and match the fingerprint that the
  generator produces for the manifest's seed. Otherwise the folder is
  *invalid* (modified, incomplete or mixed).
* **No manifest.** Every file is compared with the default-seed fingerprints.
  All nine match: the folder is synthetic (the manifest was lost). None
  match: the folder is treated as real data. Some match: *invalid*, because
  synthetic and other files are mixed.

An invalid folder is never loaded. Synthetic data generated with a
non-default seed is fully verified while its manifest is present. Without the
manifest it is refused as *mixed*, because its category-translation file does
not depend on the seed and matches the default fingerprint. Only a deliberate
edit of every file could make generated data look real (see
docs/DATA_ENGINEERING.md, "Limitations").
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Literal

from olist_analytics.schemas import ALL_TABLES
from olist_analytics.synthetic import (
    DEFAULT_SEED,
    GENERATOR_VERSION,
    MANIFEST_NAME,
    build_manifest,
    manifest_bytes,
    render_sample,
)

DatasetKind = Literal["real", "synthetic"]

# SHA-256 of every file produced by `olist-generate-sample` with the default
# seed (generator version 1). These are the committed files in data/sample/.
# tests/test_dataset_identity.py proves they equal the generator's output.
SYNTHETIC_FINGERPRINTS: dict[str, str] = {
    "olist_customers_dataset.csv": (
        "aca16563e9af1c751eccfaafb97490172653433f596331f17f91c0145f2ed11b"
    ),
    "olist_geolocation_dataset.csv": (
        "2eccca1d3c0b56f708530bdb5dcbd70192d45db479f3ed91073dcda3121f3b1f"
    ),
    "olist_order_items_dataset.csv": (
        "ad848915c0cf7de669d856bfb85a9691ab69ad43fb866ac855725b96ecdd99d0"
    ),
    "olist_order_payments_dataset.csv": (
        "0cbb02f2c8985fc8c7a8f6ecafdac8c2a231129b073da41b467ddb5ce7c3a9c6"
    ),
    "olist_order_reviews_dataset.csv": (
        "83d65d5289a04888d0731b7e12c8f0f78c84fc9c39ccca109db29a031ffb69fe"
    ),
    "olist_orders_dataset.csv": (
        "76db0a9dbcb4faaf8db00bb30fb7ae261ae56aad953c31ee9ae06a44fd7d9034"
    ),
    "olist_products_dataset.csv": (
        "507204d09e48bfb3a8c3d6971d10bfa42499880ca6038c4e7ab718383491dffd"
    ),
    "olist_sellers_dataset.csv": (
        "de196a6a66947bd870c619655f5f1207b758e1d96d89c344d33c07c8cf418eec"
    ),
    "product_category_name_translation.csv": (
        "f2daf96e585fc1331aad418225009641664d3a37b6754c4f5a6a6d766449e626"
    ),
}
SYNTHETIC_MANIFEST_SHA256 = "7691c094e9122f9d670756d8398d48507f8d9094178397f329645db93bfbedf2"


class DatasetIdentityError(ValueError):
    """The folder is neither a clean real dataset nor a clean synthetic one."""


@dataclass(frozen=True, slots=True)
class DatasetIdentity:
    kind: DatasetKind
    manifest_present: bool
    seed: int | None = None  # synthetic only
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def is_synthetic(self) -> bool:
        return self.kind == "synthetic"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


@cache
def fingerprints_for_seed(seed: int) -> dict[str, str]:
    """Fingerprints of the generator output for ``seed`` (default seed: constants)."""
    if seed == DEFAULT_SEED:
        return dict(SYNTHETIC_FINGERPRINTS)
    return {f.name: f.sha256 for f in render_sample(seed)}


@cache
def expected_manifest_sha256(seed: int) -> str:
    if seed == DEFAULT_SEED:
        return SYNTHETIC_MANIFEST_SHA256
    files = render_sample(seed)
    return hashlib.sha256(manifest_bytes(build_manifest(files, seed))).hexdigest()


def _read_manifest(path: Path) -> int:
    """Validate the manifest's structure and return its seed."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DatasetIdentityError(f"Unreadable synthetic manifest {path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("synthetic") is not True:
        raise DatasetIdentityError(f"{path.name} does not declare synthetic data")
    seed = data.get("seed")
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise DatasetIdentityError(f"{path.name} has no integer seed")
    if data.get("generator_version") != GENERATOR_VERSION:
        raise DatasetIdentityError(
            f"{path.name} was written by generator version "
            f"{data.get('generator_version')!r}; this code produces version {GENERATOR_VERSION}"
        )
    return seed


def identify_dataset(source_dir: Path) -> DatasetIdentity:
    """Classify ``source_dir``; raise :class:`DatasetIdentityError` if it is invalid."""
    names = [t.file_name for t in ALL_TABLES]
    present = {n: source_dir / n for n in names if (source_dir / n).is_file()}
    missing = sorted(set(names) - set(present))
    manifest = source_dir / MANIFEST_NAME

    if manifest.exists():
        seed = _read_manifest(manifest)
        if missing:
            raise DatasetIdentityError(
                f"Synthetic dataset in {source_dir} is incomplete; missing: {missing}"
            )
        expected = fingerprints_for_seed(seed)
        modified = sorted(n for n, p in present.items() if sha256_file(p) != expected[n])
        if modified:
            raise DatasetIdentityError(
                f"{source_dir} has a synthetic manifest (seed {seed}) but these files do not "
                f"match the generator output (modified, replaced or mixed): {modified}"
            )
        if sha256_file(manifest) != expected_manifest_sha256(seed):
            raise DatasetIdentityError(f"{manifest} differs from the generator's manifest")
        return DatasetIdentity("synthetic", True, seed)

    matching = sorted(n for n, p in present.items() if sha256_file(p) == SYNTHETIC_FINGERPRINTS[n])
    if not matching:
        return DatasetIdentity("real", False)
    if len(matching) == len(names):
        return DatasetIdentity(
            "synthetic",
            False,
            DEFAULT_SEED,
            ("identified by SHA-256 fingerprints; the synthetic manifest is missing",),
        )
    others = sorted(set(present) - set(matching))
    raise DatasetIdentityError(
        f"{source_dir} mixes synthetic files {matching} with other files {others}"
        + (f" and is missing {missing}" if missing else "")
        + ". Refusing to treat it as either real or synthetic data."
    )
