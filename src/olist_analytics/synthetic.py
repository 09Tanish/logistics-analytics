"""Deterministic SYNTHETIC sample data in the exact Olist CSV format.

!!! The data produced here is entirely fake. !!!
It exists only so that the pipeline, SQL and tests can run without the real
dataset (e.g. in cloud CI). It must never be used to report business insights.
All values are drawn independently from a seeded pseudo-random generator; no
real business relationships (e.g. delivery delay vs. review score) are
modelled.

The output reproduces the *format* quirks of the original files so the
ingestion code is exercised realistically:

* exact headers, including the source typos (``product_name_lenght``);
* UTF-8 BOM and CRLF line endings in ``product_category_name_translation.csv``;
* CRLF line endings and multi-line quoted comments in the reviews file;
* inconsistent quoting of identifiers and zip prefixes;
* zip prefixes with leading zeros (``01037``);
* blank (NULL) timestamps, categories and product dimensions;
* duplicate rows and several samples per zip prefix in geolocation;
* zip prefixes absent from geolocation and a category without translation;
* repeat customers, multi-item orders, split payments, a duplicated review_id
  and orders with more than one review.

Output is byte-for-byte reproducible for a given seed and generator version.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from olist_analytics.schemas import (
    ALL_TABLES,
    CATEGORY_TRANSLATION,
    CUSTOMERS,
    DATETIME_FORMAT,
    GEOLOCATION,
    ORDER_ITEMS,
    ORDER_PAYMENTS,
    ORDER_REVIEWS,
    ORDERS,
    PRODUCTS,
    SELLERS,
    ColumnType,
    TableSchema,
)

GENERATOR_VERSION = 1
DEFAULT_SEED = 42
MANIFEST_NAME = "SYNTHETIC_DATA_MANIFEST.json"
SYNTHETIC_WARNING = (
    "SYNTHETIC DATA - randomly generated for development and testing only. "
    "Not derived from the real Olist dataset. Do not use for business insights."
)

Cell = str | int | None
Row = Sequence[Cell]

# Approximate state-capital coordinates and real zip-prefix ranges per state.
# (state, city, lat, lng, zip_prefix_min, zip_prefix_max)
_GEOGRAPHY: tuple[tuple[str, str, float, float, int, int], ...] = (
    ("SP", "sao paulo", -23.55, -46.63, 1000, 19999),
    ("SP", "campinas", -22.91, -47.06, 13000, 13139),
    ("RJ", "rio de janeiro", -22.91, -43.17, 20000, 23799),
    ("MG", "belo horizonte", -19.92, -43.94, 30000, 31999),
    ("RS", "porto alegre", -30.03, -51.23, 90000, 91999),
    ("PR", "curitiba", -25.43, -49.27, 80000, 82999),
    ("SC", "florianopolis", -27.59, -48.55, 88000, 88099),
    ("BA", "salvador", -12.97, -38.50, 40000, 42599),
    ("DF", "brasilia", -15.79, -47.88, 70000, 72799),
    ("GO", "goiania", -16.68, -49.25, 74000, 74899),
    ("PE", "recife", -8.05, -34.88, 50000, 52999),
    ("CE", "fortaleza", -3.73, -38.52, 60000, 61599),
)

# Category names follow the real Portuguese/English naming convention.
_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("beleza_saude", "health_beauty"),
    ("informatica_acessorios", "computers_accessories"),
    ("moveis_decoracao", "furniture_decor"),
    ("esporte_lazer", "sports_leisure"),
    ("cama_mesa_banho", "bed_bath_table"),
    ("utilidades_domesticas", "housewares"),
    ("relogios_presentes", "watches_gifts"),
    ("telefonia", "telephony"),
    ("brinquedos", "toys"),
    ("automotivo", "auto"),
    ("perfumaria", "perfumery"),
    ("ferramentas_jardim", "garden_tools"),
)
# Present on products but deliberately absent from the translation table.
_UNTRANSLATED_CATEGORY = "pc_gamer"

_STATUS_WEIGHTS: tuple[tuple[str, int], ...] = (
    ("delivered", 88),
    ("shipped", 4),
    ("canceled", 2),
    ("unavailable", 2),
    ("invoiced", 1),
    ("processing", 1),
    ("created", 1),
    ("approved", 1),
)

_COMMENT_TITLES: tuple[str, ...] = (
    "Recomendo",
    "Ótimo",
    "Entrega rápida",
    "Não recebi",
    "Produto ok",
    'Bom, mas "caro"',
)
_COMMENT_MESSAGES: tuple[str, ...] = (
    "Comentário sintético de teste.",
    "Produto chegou bem, recomendo.",
    "Texto sintético, com vírgula, para testar CSV.",
    "Linha um do comentário\nlinha dois do comentário",
    'Disse "excelente" na embalagem.',
    "Prazo de entrega não cumprido.",
    "Ok.",
)

_PERIOD_START = datetime(2017, 1, 1)
_PERIOD_DAYS = 600


@dataclass(frozen=True, slots=True)
class SampleSizes:
    """Row-count knobs for the generator."""

    orders: int = 400
    persons: int = 340  # distinct customer_unique_id values (< orders => repeat buyers)
    sellers: int = 25
    products: int = 80


@dataclass(frozen=True, slots=True)
class _Place:
    state: str
    city: str
    lat: float
    lng: float
    zip_prefix: str


def _fmt_dt(value: datetime | None) -> str | None:
    return value.strftime(DATETIME_FORMAT) if value is not None else None


def _fmt_cents(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


class SyntheticOlistGenerator:
    """Builds all nine synthetic tables in memory from one seeded PRNG."""

    def __init__(self, seed: int = DEFAULT_SEED, sizes: SampleSizes | None = None) -> None:
        self.seed = seed
        self.sizes = sizes or SampleSizes()
        self._rng = random.Random(seed)
        self.tables: dict[str, list[Row]] = {}
        # order_id -> (purchase, approved, delivered-or-estimated)
        self._order_dates: dict[str, tuple[datetime, datetime | None, datetime]] = {}

    # ------------------------------------------------------------ helpers
    def _hex_id(self) -> str:
        return f"{self._rng.getrandbits(128):032x}"

    def _rand_dt(self, start: datetime, min_hours: float, max_hours: float) -> datetime:
        seconds = int(self._rng.uniform(min_hours, max_hours) * 3600)
        return start + timedelta(seconds=seconds)

    # ------------------------------------------------------------ tables
    def generate(self) -> dict[str, list[Row]]:
        """Generate every table; returns ``{table_name: rows}``."""
        places = self._build_places()
        self.tables[CATEGORY_TRANSLATION.name] = [list(c) for c in _CATEGORIES]
        self.tables[GEOLOCATION.name] = self._geolocation(places)
        sellers = self._sellers(places)
        products = self._products()
        orders, customers = self._orders_and_customers(places)
        items_total = self._order_items(orders, products, sellers)
        self._payments(orders, items_total)
        self._reviews(orders)
        self.tables[CUSTOMERS.name] = customers
        return self.tables

    def _build_places(self) -> list[_Place]:
        places: list[_Place] = []
        for state, city, lat, lng, lo, hi in _GEOGRAPHY:
            for zip_int in sorted(self._rng.sample(range(lo, hi + 1), 4)):
                places.append(_Place(state, city, lat, lng, f"{zip_int:05d}"))
        return places

    def _geolocation(self, places: list[_Place]) -> list[Row]:
        rows: list[Row] = []
        # The last place of each city is left out on purpose (soft-FK gap).
        skip = {p.zip_prefix for p in places[3::4]}
        for place in places:
            if place.zip_prefix in skip:
                continue
            for _ in range(self._rng.randint(1, 4)):
                row: list[Cell] = [
                    place.zip_prefix,
                    f"{place.lat + self._rng.uniform(-0.15, 0.15):.14f}",
                    f"{place.lng + self._rng.uniform(-0.15, 0.15):.14f}",
                    place.city,
                    place.state,
                ]
                rows.append(row)
                if self._rng.random() < 0.15:  # exact duplicate, as in the source
                    rows.append(list(row))
        return rows

    def _sellers(self, places: list[_Place]) -> list[str]:
        rows: list[Row] = []
        ids: list[str] = []
        for _ in range(self.sizes.sellers):
            place = self._rng.choice(places)
            seller_id = self._hex_id()
            ids.append(seller_id)
            rows.append([seller_id, place.zip_prefix, place.city, place.state])
        self.tables[SELLERS.name] = rows
        return ids

    def _products(self) -> list[str]:
        rows: list[Row] = []
        ids: list[str] = []
        for i in range(self.sizes.products):
            product_id = self._hex_id()
            ids.append(product_id)
            if i % 25 == 7:  # no category => the 4 catalogue attributes are blank too
                rows.append(
                    [
                        product_id,
                        None,
                        None,
                        None,
                        None,
                        self._rng.randint(100, 5000),
                        self._rng.randint(10, 60),
                        self._rng.randint(2, 40),
                        self._rng.randint(10, 50),
                    ]
                )
                continue
            category = _UNTRANSLATED_CATEGORY if i % 40 == 13 else self._rng.choice(_CATEGORIES)[0]
            blank_dims = i % 40 == 21
            rows.append(
                [
                    product_id,
                    category,
                    self._rng.randint(10, 76),
                    self._rng.randint(20, 3500),
                    self._rng.randint(1, 8),
                    None if blank_dims else self._rng.randint(50, 30000),
                    None if blank_dims else self._rng.randint(7, 105),
                    None if blank_dims else self._rng.randint(2, 105),
                    None if blank_dims else self._rng.randint(6, 118),
                ]
            )
        self.tables[PRODUCTS.name] = rows
        return ids

    def _orders_and_customers(
        self, places: list[_Place]
    ) -> tuple[list[tuple[str, str]], list[Row]]:
        """Return ``[(order_id, status)]`` and the customers rows."""
        persons = [(self._hex_id(), self._rng.choice(places)) for _ in range(self.sizes.persons)]
        statuses = [s for s, _ in _STATUS_WEIGHTS]
        weights = [w for _, w in _STATUS_WEIGHTS]

        order_rows: list[Row] = []
        customer_rows: list[Row] = []
        orders: list[tuple[str, str]] = []
        self._order_dates.clear()
        for i in range(self.sizes.orders):
            # Every person orders at least once; the rest are repeat purchases.
            unique_id, place = persons[i] if i < len(persons) else self._rng.choice(persons)
            customer_id = self._hex_id()
            customer_rows.append(
                [customer_id, unique_id, place.zip_prefix, place.city, place.state]
            )

            order_id = self._hex_id()
            status = self._rng.choices(statuses, weights)[0]
            purchase = _PERIOD_START + timedelta(seconds=self._rng.randint(0, _PERIOD_DAYS * 86400))
            approved = None
            carrier = None
            delivered = None
            if status != "created" and not (status == "canceled" and self._rng.random() < 0.5):
                approved = self._rand_dt(purchase, 0.1, 48)
            if status in {"delivered", "shipped"} and approved is not None:
                carrier = self._rand_dt(approved, 12, 120)
            if status == "delivered" and carrier is not None and self._rng.random() > 0.01:
                delivered = self._rand_dt(carrier, 48, 600)
            estimated = datetime(purchase.year, purchase.month, purchase.day) + timedelta(
                days=self._rng.randint(10, 35)
            )
            order_rows.append(
                [
                    order_id,
                    customer_id,
                    status,
                    _fmt_dt(purchase),
                    _fmt_dt(approved),
                    _fmt_dt(carrier),
                    _fmt_dt(delivered),
                    _fmt_dt(estimated),
                ]
            )
            orders.append((order_id, status))
            self._order_dates[order_id] = (purchase, approved, delivered or estimated)

        self.tables[ORDERS.name] = order_rows
        return orders, customer_rows

    def _order_items(
        self,
        orders: list[tuple[str, str]],
        products: list[str],
        sellers: list[str],
    ) -> dict[str, int]:
        """Create items; return total order value (price + freight) in cents."""
        rows: list[Row] = []
        totals: dict[str, int] = {}
        for order_id, status in orders:
            if status in {"created", "unavailable"}:
                continue  # these orders have no items in the source either
            purchase, approved, _ = self._order_dates[order_id]
            limit = self._rand_dt(approved or purchase, 48, 168)
            n_items = self._rng.choices([1, 2, 3], [80, 15, 5])[0]
            product = self._rng.choice(products)
            seller = self._rng.choice(sellers)
            for item_no in range(1, n_items + 1):
                if item_no > 1 and self._rng.random() < 0.5:  # different product in basket
                    product = self._rng.choice(products)
                    seller = self._rng.choice(sellers)
                price = self._rng.randint(500, 150000)
                freight = self._rng.randint(0, 6000)
                totals[order_id] = totals.get(order_id, 0) + price + freight
                rows.append(
                    [
                        order_id,
                        item_no,
                        product,
                        seller,
                        _fmt_dt(limit),
                        _fmt_cents(price),
                        _fmt_cents(freight),
                    ]
                )
        self.tables[ORDER_ITEMS.name] = rows
        return totals

    def _payments(self, orders: list[tuple[str, str]], totals: dict[str, int]) -> None:
        rows: list[Row] = []
        not_defined_done = False
        for order_id, status in orders:
            total = totals.get(order_id, self._rng.randint(1000, 20000))
            if status == "canceled" and not not_defined_done:
                rows.append([order_id, 1, "not_defined", 1, _fmt_cents(0)])
                not_defined_done = True
                continue
            if self._rng.random() < 0.08 and total > 2000:  # voucher + card split
                voucher = self._rng.randint(500, total // 2)
                rows.append([order_id, 1, "voucher", 1, _fmt_cents(voucher)])
                rows.append(
                    [
                        order_id,
                        2,
                        "credit_card",
                        self._rng.randint(1, 10),
                        _fmt_cents(total - voucher),
                    ]
                )
                continue
            method = self._rng.choices(
                ["credit_card", "boleto", "debit_card", "voucher"], [74, 19, 2, 5]
            )[0]
            installments = self._rng.randint(1, 10) if method == "credit_card" else 1
            rows.append([order_id, 1, method, installments, _fmt_cents(total)])
        self.tables[ORDER_PAYMENTS.name] = rows

    def _reviews(self, orders: list[tuple[str, str]]) -> None:
        rows: list[Row] = []
        shared_review_id: str | None = None
        for index, (order_id, _status) in enumerate(orders):
            forced = index in (11, 12) or index % 97 == 5  # quirk rows always get reviews
            if not forced and self._rng.random() < 0.03:
                continue  # some orders have no review
            n_reviews = 2 if index % 97 == 5 else 1
            for _ in range(n_reviews):
                _, _, reference = self._order_dates[order_id]
                created = datetime(reference.year, reference.month, reference.day) + timedelta(
                    days=1
                )
                answered = self._rand_dt(created, 2, 120)
                if index == 11:
                    shared_review_id = review_id = self._hex_id()
                elif index == 12 and shared_review_id is not None:
                    review_id = shared_review_id  # same review_id on two orders
                else:
                    review_id = self._hex_id()
                has_title = self._rng.random() < 0.12
                has_message = self._rng.random() < 0.42
                rows.append(
                    [
                        review_id,
                        order_id,
                        self._rng.randint(1, 5),
                        self._rng.choice(_COMMENT_TITLES) if has_title else None,
                        self._rng.choice(_COMMENT_MESSAGES) if has_message else None,
                        _fmt_dt(created),
                        _fmt_dt(answered),
                    ]
                )
        self.tables[ORDER_REVIEWS.name] = rows


# ---------------------------------------------------------------- writing
class _CsvFormatter:
    """Writes rows with the source's mixed quoting style.

    Headers are always quoted. Identifier and zip-prefix values are quoted at
    random (seeded) as in the original files; other values are quoted only
    when required (comma, quote or line break).
    """

    def __init__(self, rng: random.Random) -> None:
        self._rng = rng

    @staticmethod
    def _quote(value: str) -> str:
        return '"' + value.replace('"', '""') + '"'

    def format_row(self, row: Row, schema: TableSchema) -> str:
        out: list[str] = []
        for value, column in zip(row, schema.columns, strict=True):
            if value is None:
                out.append("")
                continue
            text = str(value)
            needs_quotes = any(ch in text for ch in ',"\r\n')
            maybe_quote = column.type in {ColumnType.ID, ColumnType.ZIP_PREFIX}
            if needs_quotes or (maybe_quote and self._rng.random() < 0.5):
                out.append(self._quote(text))
            else:
                out.append(text)
        return ",".join(out)

    def render(self, schema: TableSchema, rows: list[Row]) -> bytes:
        if schema.has_bom:
            # Translation file: unquoted header, exactly like the source.
            header = ",".join(schema.column_names)
        else:
            header = ",".join(self._quote(c) for c in schema.column_names)
        lines = [header, *(self.format_row(r, schema) for r in rows)]
        terminator = schema.line_terminator
        text = terminator.join(lines) + terminator
        prefix = b"\xef\xbb\xbf" if schema.has_bom else b""
        return prefix + text.encode("utf-8")


@dataclass(frozen=True, slots=True)
class SampleFile:
    """One rendered synthetic CSV file."""

    name: str
    content: bytes
    rows: int  # data rows, excluding the header

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.content).hexdigest()


def render_sample(seed: int = DEFAULT_SEED, sizes: SampleSizes | None = None) -> list[SampleFile]:
    """Generate the synthetic dataset in memory, one entry per Olist file."""
    tables = SyntheticOlistGenerator(seed, sizes).generate()
    formatter = _CsvFormatter(random.Random(seed + 1))
    return [
        SampleFile(
            name=schema.file_name,
            content=formatter.render(schema, tables[schema.name]),
            rows=len(tables[schema.name]),
        )
        for schema in ALL_TABLES
    ]


def build_manifest(files: list[SampleFile], seed: int) -> dict[str, object]:
    """Describe the generated files. Deterministic: contains no timestamps."""
    return {
        "synthetic": True,
        "warning": SYNTHETIC_WARNING,
        "generator": "olist_analytics.synthetic",
        "generator_version": GENERATOR_VERSION,
        "seed": seed,
        "files": {
            f.name: {"rows": f.rows, "bytes": len(f.content), "sha256": f.sha256}
            for f in sorted(files, key=lambda f: f.name)
        },
    }


def manifest_bytes(manifest: dict[str, object]) -> bytes:
    """Serialise a manifest exactly as it is written to disk (LF, UTF-8)."""
    return (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def write_sample(
    output_dir: Path, seed: int = DEFAULT_SEED, sizes: SampleSizes | None = None
) -> list[SampleFile]:
    """Write the synthetic CSVs and their manifest to ``output_dir``."""
    output_dir.mkdir(parents=True, exist_ok=True)
    files = render_sample(seed, sizes)
    for sample in files:
        (output_dir / sample.name).write_bytes(sample.content)
    (output_dir / MANIFEST_NAME).write_bytes(manifest_bytes(build_manifest(files, seed)))
    return files


def main(argv: list[str] | None = None) -> int:
    """CLI: ``olist-generate-sample [--output DIR] [--seed N]``."""
    parser = argparse.ArgumentParser(description="Generate SYNTHETIC Olist-format sample data.")
    parser.add_argument("--output", type=Path, default=Path("data") / "sample")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args(argv)
    files = write_sample(args.output, args.seed)
    print(SYNTHETIC_WARNING)
    for sample in files:
        print(f"  {sample.name:<42} {sample.rows:>6} rows")
    print(f"Written to {args.output.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
