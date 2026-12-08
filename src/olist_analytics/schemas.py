"""Source-file contract for the original Olist CSV dataset.

This module is the single source of truth for what the nine Olist CSV files
look like: file names, exact column order (including the original spelling
mistakes such as ``product_name_lenght``), logical types, nullability, keys
and relationships.

The contract was checked against the original Kaggle files: headers, byte
format, maximum field lengths and key uniqueness. It contains no data values.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class ColumnType(StrEnum):
    """Logical column types used to drive parsing and MySQL DDL."""

    ID = "id"  # 32-character hexadecimal hash identifier
    STRING = "string"  # short free text (city, status, category)
    TEXT = "text"  # long free text that may contain line breaks
    ZIP_PREFIX = "zip_prefix"  # 5-digit string; leading zeros are significant
    STATE = "state"  # 2-letter Brazilian state code (UF)
    INTEGER = "integer"
    DECIMAL = "decimal"  # monetary amount with 2 decimal places
    FLOAT = "float"  # coordinates
    DATETIME = "datetime"  # "YYYY-MM-DD HH:MM:SS", no time zone


@dataclass(frozen=True, slots=True)
class Column:
    """A single source column."""

    name: str
    type: ColumnType
    nullable: bool = False
    max_length: int | None = None  # observed maximum, used to size VARCHARs


@dataclass(frozen=True, slots=True)
class ForeignKey:
    """A logical relationship between two source tables.

    ``enforced`` is False for relationships that are known to have gaps in the
    original data (e.g. zip prefixes missing from the geolocation table), so
    they are checked and reported but never used as hard constraints.
    """

    columns: tuple[str, ...]
    ref_table: str
    ref_columns: tuple[str, ...]
    enforced: bool = True


@dataclass(frozen=True, slots=True)
class TableSchema:
    """Contract for one Olist CSV file."""

    name: str
    file_name: str
    columns: tuple[Column, ...]
    primary_key: tuple[str, ...] = ()
    foreign_keys: tuple[ForeignKey, ...] = ()
    has_bom: bool = False
    line_terminator: str = "\n"
    description: str = ""
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def column_names(self) -> tuple[str, ...]:
        """Column names in source file order."""
        return tuple(c.name for c in self.columns)

    def column(self, name: str) -> Column:
        """Return the column called ``name``; raise KeyError if absent."""
        for col in self.columns:
            if col.name == name:
                return col
        raise KeyError(f"{self.name} has no column {name!r}")

    def columns_of_type(self, *types: ColumnType) -> tuple[str, ...]:
        """Names of the columns whose logical type is in ``types``."""
        return tuple(c.name for c in self.columns if c.type in types)


# Source text encoding. "utf-8-sig" transparently strips the BOM that is
# present in product_category_name_translation.csv.
SOURCE_ENCODING = "utf-8-sig"
DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"

ORDER_STATUSES: tuple[str, ...] = (
    "approved",
    "canceled",
    "created",
    "delivered",
    "invoiced",
    "processing",
    "shipped",
    "unavailable",
)
PAYMENT_TYPES: tuple[str, ...] = ("boleto", "credit_card", "debit_card", "not_defined", "voucher")

_T = ColumnType

CUSTOMERS = TableSchema(
    name="customers",
    file_name="olist_customers_dataset.csv",
    description="One row per customer_id (one per order); customer_unique_id identifies a person.",
    columns=(
        Column("customer_id", _T.ID, max_length=32),
        Column("customer_unique_id", _T.ID, max_length=32),
        Column("customer_zip_code_prefix", _T.ZIP_PREFIX, max_length=5),
        Column("customer_city", _T.STRING, max_length=32),
        Column("customer_state", _T.STATE, max_length=2),
    ),
    primary_key=("customer_id",),
    foreign_keys=(
        ForeignKey(
            ("customer_zip_code_prefix",),
            "geolocation",
            ("geolocation_zip_code_prefix",),
            enforced=False,
        ),
    ),
)

GEOLOCATION = TableSchema(
    name="geolocation",
    file_name="olist_geolocation_dataset.csv",
    description="Zip prefix to lat/lng samples; many rows per prefix.",
    columns=(
        Column("geolocation_zip_code_prefix", _T.ZIP_PREFIX, max_length=5),
        Column("geolocation_lat", _T.FLOAT),
        Column("geolocation_lng", _T.FLOAT),
        Column("geolocation_city", _T.STRING, max_length=38),
        Column("geolocation_state", _T.STATE, max_length=2),
    ),
    notes=("No primary key: contains many (and exact duplicate) rows per zip prefix.",),
)

ORDER_ITEMS = TableSchema(
    name="order_items",
    file_name="olist_order_items_dataset.csv",
    description="One row per item within an order.",
    columns=(
        Column("order_id", _T.ID, max_length=32),
        Column("order_item_id", _T.INTEGER),
        Column("product_id", _T.ID, max_length=32),
        Column("seller_id", _T.ID, max_length=32),
        Column("shipping_limit_date", _T.DATETIME),
        Column("price", _T.DECIMAL),
        Column("freight_value", _T.DECIMAL),
    ),
    primary_key=("order_id", "order_item_id"),
    foreign_keys=(
        ForeignKey(("order_id",), "orders", ("order_id",)),
        ForeignKey(("product_id",), "products", ("product_id",)),
        ForeignKey(("seller_id",), "sellers", ("seller_id",)),
    ),
)

ORDER_PAYMENTS = TableSchema(
    name="order_payments",
    file_name="olist_order_payments_dataset.csv",
    description="One row per payment instalment plan / method used on an order.",
    columns=(
        Column("order_id", _T.ID, max_length=32),
        Column("payment_sequential", _T.INTEGER),
        Column("payment_type", _T.STRING, max_length=11),
        Column("payment_installments", _T.INTEGER),
        Column("payment_value", _T.DECIMAL),
    ),
    primary_key=("order_id", "payment_sequential"),
    foreign_keys=(ForeignKey(("order_id",), "orders", ("order_id",)),),
)

ORDER_REVIEWS = TableSchema(
    name="order_reviews",
    file_name="olist_order_reviews_dataset.csv",
    description="Customer satisfaction surveys.",
    columns=(
        Column("review_id", _T.ID, max_length=32),
        Column("order_id", _T.ID, max_length=32),
        Column("review_score", _T.INTEGER),
        Column("review_comment_title", _T.TEXT, nullable=True, max_length=26),
        Column("review_comment_message", _T.TEXT, nullable=True, max_length=208),
        Column("review_creation_date", _T.DATETIME),
        Column("review_answer_timestamp", _T.DATETIME),
    ),
    primary_key=("review_id", "order_id"),
    foreign_keys=(ForeignKey(("order_id",), "orders", ("order_id",)),),
    line_terminator="\r\n",
    notes=(
        "review_id alone is NOT unique and an order can have several reviews.",
        "Comment fields contain embedded line breaks inside quoted values.",
    ),
)

ORDERS = TableSchema(
    name="orders",
    file_name="olist_orders_dataset.csv",
    description="One row per order with its lifecycle timestamps.",
    columns=(
        Column("order_id", _T.ID, max_length=32),
        Column("customer_id", _T.ID, max_length=32),
        Column("order_status", _T.STRING, max_length=11),
        Column("order_purchase_timestamp", _T.DATETIME),
        Column("order_approved_at", _T.DATETIME, nullable=True),
        Column("order_delivered_carrier_date", _T.DATETIME, nullable=True),
        Column("order_delivered_customer_date", _T.DATETIME, nullable=True),
        Column("order_estimated_delivery_date", _T.DATETIME),
    ),
    primary_key=("order_id",),
    foreign_keys=(ForeignKey(("customer_id",), "customers", ("customer_id",)),),
)

PRODUCTS = TableSchema(
    name="products",
    file_name="olist_products_dataset.csv",
    description="Product catalogue attributes (column names keep the source typos).",
    columns=(
        Column("product_id", _T.ID, max_length=32),
        Column("product_category_name", _T.STRING, nullable=True, max_length=46),
        Column("product_name_lenght", _T.INTEGER, nullable=True),
        Column("product_description_lenght", _T.INTEGER, nullable=True),
        Column("product_photos_qty", _T.INTEGER, nullable=True),
        Column("product_weight_g", _T.INTEGER, nullable=True),
        Column("product_length_cm", _T.INTEGER, nullable=True),
        Column("product_height_cm", _T.INTEGER, nullable=True),
        Column("product_width_cm", _T.INTEGER, nullable=True),
    ),
    primary_key=("product_id",),
    foreign_keys=(
        ForeignKey(
            ("product_category_name",),
            "category_translation",
            ("product_category_name",),
            enforced=False,
        ),
    ),
    notes=("Some category names have no English translation.",),
)

SELLERS = TableSchema(
    name="sellers",
    file_name="olist_sellers_dataset.csv",
    description="Marketplace sellers and their location.",
    columns=(
        Column("seller_id", _T.ID, max_length=32),
        Column("seller_zip_code_prefix", _T.ZIP_PREFIX, max_length=5),
        Column("seller_city", _T.STRING, max_length=40),
        Column("seller_state", _T.STATE, max_length=2),
    ),
    primary_key=("seller_id",),
    foreign_keys=(
        ForeignKey(
            ("seller_zip_code_prefix",),
            "geolocation",
            ("geolocation_zip_code_prefix",),
            enforced=False,
        ),
    ),
)

CATEGORY_TRANSLATION = TableSchema(
    name="category_translation",
    file_name="product_category_name_translation.csv",
    description="Portuguese to English product category names.",
    columns=(
        Column("product_category_name", _T.STRING, max_length=46),
        Column("product_category_name_english", _T.STRING, max_length=39),
    ),
    primary_key=("product_category_name",),
    has_bom=True,
    line_terminator="\r\n",
)

# Ordered so that every table comes after the tables it references.
ALL_TABLES: tuple[TableSchema, ...] = (
    CATEGORY_TRANSLATION,
    GEOLOCATION,
    CUSTOMERS,
    SELLERS,
    PRODUCTS,
    ORDERS,
    ORDER_ITEMS,
    ORDER_PAYMENTS,
    ORDER_REVIEWS,
)

TABLES_BY_NAME: dict[str, TableSchema] = {t.name: t for t in ALL_TABLES}
TABLES_BY_FILE: dict[str, TableSchema] = {t.file_name: t for t in ALL_TABLES}


def get_table(name: str) -> TableSchema:
    """Return a table contract by logical name (e.g. ``"orders"``)."""
    try:
        return TABLES_BY_NAME[name]
    except KeyError:
        raise KeyError(
            f"Unknown Olist table {name!r}; expected one of {sorted(TABLES_BY_NAME)}"
        ) from None
