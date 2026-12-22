"""Cleaning and standardisation rules: raw text values to typed staging data.

All functions here are pure (no database access), so every rule is unit
tested. The raw layer is never modified: these functions read raw values and
return new, typed frames plus three kinds of audit records:

* :class:`AuditEntry`: how many values or rows a rule changed (per table).
* :class:`Issue`: a record that was kept but has a questionable value. The
  record is loaded and the issue is logged with the observed raw value.
* :class:`QuarantinedRecord`: a record that cannot be loaded into staging (for
  example an invalid key or an orphan). It is moved to the quarantine with its
  raw values, never silently deleted.

Every rule has an ID in :data:`RULES`; docs/CLEANING_RULES.md describes them.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

import pandas as pd

from olist_analytics.schemas import (
    ALL_TABLES,
    DATETIME_FORMAT,
    ORDER_STATUSES,
    PAYMENT_TYPES,
    TABLES_BY_NAME,
    ColumnType,
    TableSchema,
)

Severity = Literal["error", "warning", "info"]
# "source": the issue is about a record read from a raw table.
# "pipeline": the issue is about a row the pipeline added (supplemental
# category translations); it traces to the raw records that required it.
IssueOrigin = Literal["source", "pipeline"]

# 26 states + Distrito Federal.
BR_STATES: frozenset[str] = frozenset(
    (
        "AC",
        "AL",
        "AM",
        "AP",
        "BA",
        "CE",
        "DF",
        "ES",
        "GO",
        "MA",
        "MG",
        "MS",
        "MT",
        "PA",
        "PB",
        "PE",
        "PI",
        "PR",
        "RJ",
        "RN",
        "RO",
        "RR",
        "RS",
        "SC",
        "SE",
        "SP",
        "TO",
    )
)
# Bounding box of Brazil including its Atlantic islands (lat_min, lat_max, lng_min, lng_max).
BRAZIL_BOUNDS: tuple[float, float, float, float] = (-33.76, 5.28, -73.99, -28.80)

# Categories that appear in products but are missing from the official
# translation file. Documented, supplemental mappings (flagged in staging).
SUPPLEMENTAL_CATEGORY_TRANSLATIONS: dict[str, str] = {
    "pc_gamer": "pc_gamer",
    "portateis_cozinha_e_preparadores_de_alimentos": "portable_kitchen_and_food_preparers",
}

RULES: dict[str, str] = {
    "EXACT_DUPLICATE_REMOVED": "Row identical to an earlier row in every source column; "
    "the first occurrence is kept (all copies remain in the raw layer).",
    "WHITESPACE_TRIMMED": "Leading/trailing whitespace removed from a value.",
    "LINE_BREAKS_NORMALISED": "CRLF/CR line breaks inside text converted to LF.",
    "BLANK_TO_NULL": "Empty source value converted to NULL.",
    "ID_LOWERCASED": "Hash identifier converted to lower case.",
    "TEXT_STANDARDISED": "Value lower-cased; place names also stripped of accents "
    "and repeated spaces.",
    "STATE_UPPERCASED": "State code converted to upper case.",
    "ZIP_ZERO_PADDED": "Zip prefix shorter than 5 digits left-padded with zeros.",
    "INVALID_VALUE_SET_NULL": "Optional value could not be parsed for its type; set to NULL.",
    "MISSING_REQUIRED_VALUE": "Required value is blank; record quarantined.",
    "INVALID_REQUIRED_VALUE": "Required value could not be parsed or is out of range; "
    "record quarantined.",
    "DUPLICATE_KEY": "Primary key already used by an earlier record with different values; "
    "the later record is quarantined.",
    "ORPHAN_RECORD": "Foreign key has no matching parent record; record quarantined.",
    "UNEXPECTED_VALUE": "Value outside the documented set of accepted values (kept).",
    "DATE_HAS_TIME_COMPONENT": "Date-only column had a non-midnight time; time dropped.",
    "ORDER_TIMESTAMP_SEQUENCE": "Order lifecycle timestamps are out of chronological order (kept).",
    "ORDER_STATUS_DATE_MISMATCH": "Delivery date is inconsistent with the order status (kept).",
    "COORDINATES_OUTSIDE_BRAZIL": "Geolocation outside Brazil's bounding box; kept but "
    "excluded from the per-zip coordinates.",
    "PAYMENT_ZERO_INSTALLMENTS": "Payment with 0 instalments (kept).",
    "PAYMENT_ZERO_VALUE": "Payment with value 0.00 (kept).",
    "PAYMENT_TYPE_NOT_DEFINED": "Payment type 'not_defined' (kept).",
    "REVIEW_ANSWERED_BEFORE_CREATION": "Review answer timestamp earlier than creation date (kept).",
    "PRODUCT_CATEGORY_MISSING": "Product has no category (kept, category NULL).",
    "PRODUCT_DIMENSIONS_MISSING": "Product weight or dimensions missing (kept, NULL).",
    "CATEGORY_TRANSLATION_SUPPLEMENTED": "Category missing from the translation file; a "
    "documented supplemental English name is used.",
    "CATEGORY_UNTRANSLATED": "Category has no translation at all; the Portuguese name is used "
    "as the English name.",
}

_ID_RE = r"[0-9a-f]{32}"
_INT_RE = r"\d+"
_DECIMAL_RE = r"\d+(\.\d+)?"
_FLOAT_RE = r"-?\d+(\.\d+)?([eE][-+]?\d+)?"
_CENT = Decimal("0.01")


# ---------------------------------------------------------------- records
@dataclass(frozen=True, slots=True)
class AuditEntry:
    table: str
    rule_id: str
    rows_affected: int


@dataclass(frozen=True, slots=True)
class Issue:
    """A kept record flagged by a rule, traceable to its raw source record.

    ``source_table`` / ``record_number`` identify the raw record the issue
    traces to (``_record_number`` in the latest raw load of ``source_table``).
    For ``origin == "pipeline"`` the flagged row was added by the pipeline;
    ``source_table`` is then the table whose records required it and
    ``record_number`` the first of those records.
    """

    table: str
    record_key: str
    column: str | None
    rule_id: str
    severity: Severity
    observed_value: str | None
    action: str
    record_number: int | None = None
    origin: IssueOrigin = "source"
    source_table: str | None = None

    @property
    def traced_table(self) -> str:
        """Raw table holding the record this issue traces to."""
        return self.source_table or self.table

    @property
    def description(self) -> str:
        """The rule's documented description."""
        return RULES[self.rule_id]


@dataclass(frozen=True, slots=True)
class QuarantinedRecord:
    table: str
    record_number: int
    rule_id: str
    reason: str
    record_json: str  # raw source values, exactly as loaded


# ---------------------------------------------------------------- staging specs
@dataclass(frozen=True, slots=True)
class StagingSpec:
    """How one source table maps to its staging table."""

    table: TableSchema
    required: frozenset[str]  # source columns that must be valid, else quarantine
    renames: dict[str, str] = field(default_factory=dict)  # source -> staging name
    date_only: frozenset[str] = frozenset()  # DATETIME columns stored as DATE
    place_columns: frozenset[str] = frozenset()  # city names: accent-stripped

    def staging_name(self, source: str) -> str:
        return self.renames.get(source, source)


SPECS: dict[str, StagingSpec] = {
    "category_translation": StagingSpec(
        TABLES_BY_NAME["category_translation"],
        required=frozenset({"product_category_name", "product_category_name_english"}),
    ),
    "geolocation": StagingSpec(
        TABLES_BY_NAME["geolocation"],
        required=frozenset({"geolocation_zip_code_prefix", "geolocation_lat", "geolocation_lng"}),
        place_columns=frozenset({"geolocation_city"}),
    ),
    "customers": StagingSpec(
        TABLES_BY_NAME["customers"],
        required=frozenset({"customer_id", "customer_unique_id"}),
        place_columns=frozenset({"customer_city"}),
    ),
    "sellers": StagingSpec(
        TABLES_BY_NAME["sellers"],
        required=frozenset({"seller_id"}),
        place_columns=frozenset({"seller_city"}),
    ),
    "products": StagingSpec(
        TABLES_BY_NAME["products"],
        required=frozenset({"product_id"}),
        renames={
            "product_name_lenght": "product_name_length",
            "product_description_lenght": "product_description_length",
        },
    ),
    "orders": StagingSpec(
        TABLES_BY_NAME["orders"],
        required=frozenset(
            {
                "order_id",
                "customer_id",
                "order_status",
                "order_purchase_timestamp",
                "order_estimated_delivery_date",
            }
        ),
        date_only=frozenset({"order_estimated_delivery_date"}),
    ),
    "order_items": StagingSpec(
        TABLES_BY_NAME["order_items"],
        required=frozenset(TABLES_BY_NAME["order_items"].column_names),
    ),
    "order_payments": StagingSpec(
        TABLES_BY_NAME["order_payments"],
        required=frozenset(TABLES_BY_NAME["order_payments"].column_names),
    ),
    "order_reviews": StagingSpec(
        TABLES_BY_NAME["order_reviews"],
        required=frozenset(
            {
                "review_id",
                "order_id",
                "review_score",
                "review_creation_date",
                "review_answer_timestamp",
            }
        ),
        date_only=frozenset({"review_creation_date"}),
    ),
}

# Accepted values for low-cardinality columns (checked after standardisation).
ACCEPTED_VALUES: dict[tuple[str, str], frozenset[str]] = {
    ("orders", "order_status"): frozenset(ORDER_STATUSES),
    ("order_payments", "payment_type"): frozenset(PAYMENT_TYPES),
}
# Inclusive ranges for required numeric columns (outside => quarantine).
VALUE_RANGES: dict[tuple[str, str], tuple[int, int]] = {
    ("order_reviews", "review_score"): (1, 5),
    ("order_items", "order_item_id"): (1, 1000),
    ("order_payments", "payment_sequential"): (1, 1000),
}


# ---------------------------------------------------------------- helpers
def normalize_place_name(value: str) -> str:
    """Lower-case, strip accents and collapse whitespace: 'São  Paulo' -> 'sao paulo'."""
    decomposed = unicodedata.normalize("NFKD", value)
    without_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(without_marks.lower().split())


def parse_decimal(value: str) -> Decimal | None:
    """Parse a non-negative amount with at most 2 decimals; None if invalid."""
    if not re.fullmatch(_DECIMAL_RE, value):
        return None
    try:
        amount = Decimal(value)
    except InvalidOperation:  # pragma: no cover - guarded by the regex
        return None
    return amount if amount == amount.quantize(_CENT) else None


def _is_null(value: Any) -> bool:
    return value is None or (not isinstance(value, str | Decimal) and bool(pd.isna(value)))


def _truncate(value: Any, limit: int = 255) -> str | None:
    if _is_null(value):
        return None
    text = str(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."


class _Collector:
    """Accumulates audit entries, issues and quarantined records for one table."""

    def __init__(self, table: TableSchema, raw: pd.DataFrame) -> None:
        self.table = table
        self.raw = raw  # original raw values, same index as the working frame
        self.audit: dict[str, int] = {}
        self.issues: list[Issue] = []
        self.quarantine: list[QuarantinedRecord] = []

    def count(self, rule_id: str, n: int) -> None:
        if n:
            self.audit[rule_id] = self.audit.get(rule_id, 0) + int(n)

    def record_key(self, index: Any) -> str:
        raw_row = self.raw.loc[index]
        if self.table.primary_key:
            return "|".join(str(raw_row[c]) for c in self.table.primary_key)[:100]
        return f"record {int(raw_row['_record_number'])}"

    def add_issues(
        self,
        frame: pd.DataFrame,
        mask: pd.Series,
        rule_id: str,
        severity: Severity,
        action: str,
        column: str | None = None,
        observed: Callable[[pd.Series], Any] | None = None,
    ) -> None:
        """Log one issue per row of ``frame`` selected by ``mask``."""
        mask = mask.fillna(False).astype(bool)
        selected = frame[mask]
        self.count(rule_id, len(selected))
        for index, row in selected.iterrows():
            value = observed(row) if observed else (row[column] if column else None)
            self.issues.append(
                Issue(
                    self.table.name,
                    self.record_key(index),
                    column,
                    rule_id,
                    severity,
                    _truncate(value),
                    action,
                    record_number=int(self.raw.loc[index, "_record_number"]),
                )
            )

    def quarantine_rows(
        self, frame: pd.DataFrame, mask: pd.Series, rule_id: str, reason: Callable[[Any], str]
    ) -> pd.DataFrame:
        """Move rows selected by ``mask`` to the quarantine; return the remaining rows."""
        mask = mask.fillna(False).astype(bool)
        selected = frame[mask]
        self.count(rule_id, len(selected))
        for index in selected.index:
            raw_row = self.raw.loc[index]
            record = {c: raw_row[c] for c in self.table.column_names}
            self.quarantine.append(
                QuarantinedRecord(
                    self.table.name,
                    int(raw_row["_record_number"]),
                    rule_id,
                    reason(index)[:500],
                    json.dumps(record, ensure_ascii=False),
                )
            )
        return frame[~mask].copy()


@dataclass(frozen=True, slots=True)
class DuplicateGroup:
    """One set of raw records identical in every source column.

    Only record positions and a hash are kept, never the values: the values
    stay in the raw layer, where every copy can be looked up by
    ``(_load_id, _record_number)``.
    """

    table: str
    row_hash: str  # duplicate_row_hash() of the shared source values
    survivor_record_number: int  # first occurrence, kept in staging
    removed_record_numbers: tuple[int, ...]  # later copies, not staged

    @property
    def copies_removed(self) -> int:
        return len(self.removed_record_numbers)


def duplicate_row_hash(values: Sequence[str]) -> str:
    """SHA-256 of a raw record's source values, in source column order.

    The values are serialised as a JSON array exactly like MySQL's
    ``JSON_ARRAY`` prints it, so the hash can be recomputed from the raw
    layer in SQL, whatever the client character set:
    ``SHA2(CAST(JSON_ARRAY(col1, col2, ...) AS CHAR CHARACTER SET utf8mb4), 256)``.
    Group by this expression, not by the columns: raw columns use the PAD SPACE
    collation ``utf8mb4_bin``, which would merge values differing only in
    trailing spaces, whereas the hash, like pandas, keeps them apart.
    """
    payload = json.dumps(list(values), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def find_duplicate_groups(raw: pd.DataFrame, table: TableSchema) -> list[DuplicateGroup]:
    """Groups of exact duplicate raw records, ordered by survivor record number.

    The survivor is the first record of each group in file order, the same row
    ``DataFrame.duplicated(keep="first")`` keeps.
    """
    columns = list(table.column_names)
    involved = raw.duplicated(subset=columns, keep=False)
    if not involved.any():
        return []
    subset = raw.loc[involved, ["_record_number", *columns]]
    groups: list[DuplicateGroup] = []
    for key, numbers in subset.groupby(columns, sort=False)["_record_number"]:
        values = key if isinstance(key, tuple) else (key,)
        ordered = [int(n) for n in numbers]
        groups.append(
            DuplicateGroup(
                table.name,
                duplicate_row_hash([str(v) for v in values]),
                ordered[0],
                tuple(ordered[1:]),
            )
        )
    return sorted(groups, key=lambda g: g.survivor_record_number)


@dataclass(slots=True)
class CleanTable:
    """A cleaned table ready for staging, with its audit trail."""

    name: str
    frame: pd.DataFrame  # staging column names + _record_number
    rows_in: int
    exact_duplicates_removed: int
    audit: dict[str, int]
    issues: list[Issue]
    quarantine: list[QuarantinedRecord]
    duplicate_groups: list[DuplicateGroup] = field(default_factory=list)

    @property
    def audit_entries(self) -> list[AuditEntry]:
        return [AuditEntry(self.name, rule, n) for rule, n in sorted(self.audit.items())]


# ---------------------------------------------------------------- per-table cleaning
def raw_frame(
    table: TableSchema, record_numbers: Iterable[int], records: Iterable[tuple[str, ...]]
) -> pd.DataFrame:
    """Build the raw input frame (all values as strings) used by :func:`clean_table`."""
    frame = pd.DataFrame(list(records), columns=list(table.column_names), dtype=object)
    frame.insert(0, "_record_number", list(record_numbers))
    return frame


def _standardise_text(df: pd.DataFrame, spec: StagingSpec, col: _Collector) -> None:
    """Trim, normalise line breaks and convert blanks to NULL (in place)."""
    trimmed = 0
    breaks = 0
    blanks = 0
    for column in spec.table.columns:
        series = df[column.name]
        if column.type is ColumnType.TEXT:
            normalised = series.str.replace("\r\n", "\n", regex=False).str.replace(
                "\r", "\n", regex=False
            )
            breaks += int((normalised != series).sum())
            series = normalised
        stripped = series.str.strip()
        trimmed += int((stripped != series).sum())
        blank = stripped == ""
        blanks += int(blank.sum())
        df[column.name] = stripped.where(~blank, None)
    col.count("LINE_BREAKS_NORMALISED", breaks)
    col.count("WHITESPACE_TRIMMED", trimmed)
    col.count("BLANK_TO_NULL", blanks)


def _convert_column(
    df: pd.DataFrame, spec: StagingSpec, column_name: str, ctype: ColumnType, col: _Collector
) -> tuple[pd.Series, pd.Series]:
    """Return (converted values, invalid mask) for one column."""
    series = df[column_name]
    present = series.notna()
    table = spec.table.name

    if ctype is ColumnType.ID:
        lowered = series.str.lower()
        col.count("ID_LOWERCASED", int((present & (lowered != series)).sum()))
        valid = lowered.str.fullmatch(_ID_RE, na=False)
        return lowered.where(valid, None), present & ~valid

    if ctype is ColumnType.ZIP_PREFIX:
        digits = series.str.fullmatch(r"\d{1,5}", na=False)
        short = digits & (series.str.len() < 5)
        col.add_issues(
            df,
            short,
            "ZIP_ZERO_PADDED",
            "warning",
            "left-padded with zeros to 5 digits",
            column_name,
        )
        padded = series.where(~short, series.str.zfill(5))
        return padded.where(digits, None), present & ~digits

    if ctype is ColumnType.STATE:
        upper = series.str.upper()
        col.count("STATE_UPPERCASED", int((present & (upper != series)).sum()))
        valid = upper.isin(BR_STATES)
        return upper.where(valid, None), present & ~valid

    if ctype is ColumnType.STRING:
        if column_name in spec.place_columns:
            mapping = {v: normalize_place_name(v) for v in series.dropna().unique()}
            standard = series.map(mapping)
        else:
            standard = series.str.lower()
        col.count("TEXT_STANDARDISED", int((present & (standard != series)).sum()))
        return standard, pd.Series(False, index=df.index)

    if ctype is ColumnType.TEXT:
        return series, pd.Series(False, index=df.index)

    if ctype is ColumnType.INTEGER:
        valid = series.str.fullmatch(_INT_RE, na=False)
        numbers = pd.to_numeric(series.where(valid, None), errors="coerce").astype("Int64")
        bounds = VALUE_RANGES.get((table, column_name))
        if bounds is not None:
            in_range = numbers.between(*bounds).fillna(False).astype(bool)
            valid = valid & in_range
            numbers = numbers.where(valid, pd.NA)
        return numbers, present & ~valid

    if ctype is ColumnType.DECIMAL:
        parsed = series.map(lambda v: None if _is_null(v) else parse_decimal(str(v)))
        return parsed, present & parsed.isna()

    if ctype is ColumnType.FLOAT:
        valid = series.str.fullmatch(_FLOAT_RE, na=False)
        numbers = pd.to_numeric(series.where(valid, None), errors="coerce").astype("float64")
        return numbers, present & ~valid

    if ctype is ColumnType.DATETIME:
        parsed = pd.to_datetime(series, format=DATETIME_FORMAT, errors="coerce")
        return parsed, present & parsed.isna()

    raise AssertionError(f"unhandled column type {ctype}")  # pragma: no cover


def _const_reason(message: str) -> Callable[[Any], str]:
    """Return a quarantine-reason callback that ignores the row and returns ``message``."""

    def reason(_index: Any) -> str:
        return message

    return reason


def _value_reason(prefix: str, values: pd.Series) -> Callable[[Any], str]:
    """Return a quarantine-reason callback that appends the offending value of the row."""

    def reason(index: Any) -> str:
        return f"{prefix} {values.loc[index]!r}"

    return reason


def _convert_types(df: pd.DataFrame, spec: StagingSpec, col: _Collector) -> pd.DataFrame:
    for column in spec.table.columns:
        name = column.name
        original = df[name]
        converted, invalid = _convert_column(df, spec, name, column.type, col)
        missing = original.isna()
        if name in spec.required:
            df = col.quarantine_rows(
                df,
                missing.reindex(df.index, fill_value=False),
                "MISSING_REQUIRED_VALUE",
                _const_reason(f"required column {name} is blank"),
            )
            bad = invalid.reindex(df.index, fill_value=False)
            df = col.quarantine_rows(
                df,
                bad,
                "INVALID_REQUIRED_VALUE",
                _value_reason(f"required column {name} has invalid value", original),
            )
            df[name] = converted.reindex(df.index)
        else:
            col.add_issues(
                df,
                invalid.reindex(df.index, fill_value=False),
                "INVALID_VALUE_SET_NULL",
                "warning",
                "value set to NULL",
                name,
            )
            df[name] = converted.reindex(df.index)
    return df


def _date_only(df: pd.DataFrame, spec: StagingSpec, col: _Collector) -> None:
    for name in spec.date_only:
        series = df[name]
        has_time = series.notna() & (series != series.dt.normalize())
        col.add_issues(
            df, has_time, "DATE_HAS_TIME_COMPONENT", "warning", "time part dropped", name
        )
        df[name] = series.dt.normalize()


def _accepted_values(df: pd.DataFrame, spec: StagingSpec, col: _Collector) -> None:
    for (table, name), accepted in ACCEPTED_VALUES.items():
        if table == spec.table.name:
            unexpected = df[name].notna() & ~df[name].isin(accepted)
            col.add_issues(df, unexpected, "UNEXPECTED_VALUE", "warning", "kept as is", name)


def _drop_duplicate_keys(df: pd.DataFrame, spec: StagingSpec, col: _Collector) -> pd.DataFrame:
    key = list(spec.table.primary_key)
    if not key:
        return df
    duplicated = df.duplicated(subset=key, keep="first")
    return col.quarantine_rows(
        df,
        duplicated,
        "DUPLICATE_KEY",
        lambda i: f"primary key {tuple(df.loc[i, k] for k in key)} already used",
    )


# ---------------------------------------------------------------- table-specific rules
def _orders_rules(df: pd.DataFrame, col: _Collector) -> None:
    purchase = df["order_purchase_timestamp"]
    approved = df["order_approved_at"]
    carrier = df["order_delivered_carrier_date"]
    delivered = df["order_delivered_customer_date"]
    checks = [
        ("order_approved_at", approved < purchase, "approved before purchase"),
        ("order_delivered_carrier_date", carrier < purchase, "handed to carrier before purchase"),
        ("order_delivered_carrier_date", carrier < approved, "handed to carrier before approval"),
        ("order_delivered_customer_date", delivered < purchase, "delivered before purchase"),
        ("order_delivered_customer_date", delivered < carrier, "delivered before carrier pickup"),
    ]
    for column, mask, text in checks:
        col.add_issues(
            df, mask.fillna(False), "ORDER_TIMESTAMP_SEQUENCE", "warning", f"kept: {text}", column
        )
    status = df["order_status"]
    delivered_missing = (status == "delivered") & delivered.isna()
    col.add_issues(
        df,
        delivered_missing,
        "ORDER_STATUS_DATE_MISMATCH",
        "warning",
        "kept: status delivered but no delivery date",
        "order_delivered_customer_date",
    )
    delivered_unexpected = status.isin(["canceled", "unavailable"]) & delivered.notna()
    col.add_issues(
        df,
        delivered_unexpected,
        "ORDER_STATUS_DATE_MISMATCH",
        "warning",
        "kept: delivery date present on a canceled/unavailable order",
        "order_status",
    )


def _payments_rules(df: pd.DataFrame, col: _Collector) -> None:
    col.add_issues(
        df,
        df["payment_installments"] == 0,
        "PAYMENT_ZERO_INSTALLMENTS",
        "warning",
        "kept",
        "payment_installments",
    )
    col.add_issues(
        df,
        df["payment_value"].map(lambda v: v == 0),
        "PAYMENT_ZERO_VALUE",
        "info",
        "kept",
        "payment_value",
    )
    col.add_issues(
        df,
        df["payment_type"] == "not_defined",
        "PAYMENT_TYPE_NOT_DEFINED",
        "warning",
        "kept",
        "payment_type",
    )


def _reviews_rules(df: pd.DataFrame, col: _Collector) -> None:
    early = df["review_answer_timestamp"] < df["review_creation_date"]
    col.add_issues(
        df,
        early.fillna(False),
        "REVIEW_ANSWERED_BEFORE_CREATION",
        "warning",
        "kept",
        "review_answer_timestamp",
    )


def _products_rules(df: pd.DataFrame, col: _Collector) -> None:
    col.add_issues(
        df,
        df["product_category_name"].isna(),
        "PRODUCT_CATEGORY_MISSING",
        "info",
        "kept with NULL category",
        "product_category_name",
    )
    dims = ["product_weight_g", "product_length_cm", "product_height_cm", "product_width_cm"]
    col.add_issues(
        df,
        df[dims].isna().any(axis=1),
        "PRODUCT_DIMENSIONS_MISSING",
        "info",
        "kept with NULL weight/dimensions",
        None,
    )


def _geolocation_rules(df: pd.DataFrame, col: _Collector) -> None:
    lat_min, lat_max, lng_min, lng_max = BRAZIL_BOUNDS
    inside = df["geolocation_lat"].between(lat_min, lat_max) & df["geolocation_lng"].between(
        lng_min, lng_max
    )
    col.add_issues(
        df,
        ~inside,
        "COORDINATES_OUTSIDE_BRAZIL",
        "warning",
        "kept; excluded from per-zip coordinates",
        None,
        observed=lambda row: f"{row['geolocation_lat']},{row['geolocation_lng']}",
    )
    df["is_within_brazil"] = inside.astype(int)


_TABLE_RULES: dict[str, Callable[[pd.DataFrame, _Collector], None]] = {
    "orders": _orders_rules,
    "order_payments": _payments_rules,
    "order_reviews": _reviews_rules,
    "products": _products_rules,
    "geolocation": _geolocation_rules,
}


def clean_table(raw: pd.DataFrame, table_name: str) -> CleanTable:
    """Apply all single-table rules to one raw frame (see module docstring)."""
    spec = SPECS[table_name]
    raw = raw.reset_index(drop=True)
    col = _Collector(spec.table, raw)
    rows_in = len(raw)

    duplicated = raw.duplicated(subset=list(spec.table.column_names), keep="first")
    exact_duplicates = int(duplicated.sum())
    col.count("EXACT_DUPLICATE_REMOVED", exact_duplicates)
    duplicate_groups = find_duplicate_groups(raw, spec.table)
    if sum(g.copies_removed for g in duplicate_groups) != exact_duplicates:  # pragma: no cover
        raise AssertionError(f"{table_name}: duplicate groups do not match the removed rows")
    df = raw[~duplicated].copy()

    _standardise_text(df, spec, col)
    df = _convert_types(df, spec, col)
    _date_only(df, spec, col)
    _accepted_values(df, spec, col)
    df = _drop_duplicate_keys(df, spec, col)
    rule = _TABLE_RULES.get(table_name)
    if rule is not None:
        rule(df, col)

    df = df.rename(columns=spec.renames)
    return CleanTable(
        name=table_name,
        frame=df,
        rows_in=rows_in,
        exact_duplicates_removed=exact_duplicates,
        audit=col.audit,
        issues=col.issues,
        quarantine=col.quarantine,
        duplicate_groups=duplicate_groups,
    )


# ---------------------------------------------------------------- cross-table rules
def _translate_categories(tables: dict[str, CleanTable]) -> None:
    translation = tables["category_translation"]
    products = tables["products"]
    trans_frame = translation.frame.copy()
    trans_frame["is_supplemental"] = 0
    known = dict(
        zip(
            trans_frame["product_category_name"],
            trans_frame["product_category_name_english"],
            strict=True,
        )
    )
    used = sorted(set(products.frame["product_category_name"].dropna()))
    extra_rows = []
    for category in used:
        if category in known:
            continue
        if category in SUPPLEMENTAL_CATEGORY_TRANSLATIONS:
            english, rule = (
                SUPPLEMENTAL_CATEGORY_TRANSLATIONS[category],
                "CATEGORY_TRANSLATION_SUPPLEMENTED",
            )
        else:
            english, rule = category, "CATEGORY_UNTRANSLATED"
        known[category] = english
        extra_rows.append(
            {
                "_record_number": None,
                "product_category_name": category,
                "product_category_name_english": english,
                "is_supplemental": 1,
            }
        )
        translation.audit[rule] = translation.audit.get(rule, 0) + 1
        referencing = products.frame.loc[
            products.frame["product_category_name"] == category, "_record_number"
        ]
        translation.issues.append(
            Issue(
                "category_translation",
                category,
                "product_category_name_english",
                rule,
                "warning" if rule == "CATEGORY_UNTRANSLATED" else "info",
                category,
                f"english name set to '{english}'",
                record_number=int(referencing.min()),
                origin="pipeline",
                source_table="products",
            )
        )
    if extra_rows:
        trans_frame = pd.concat([trans_frame, pd.DataFrame(extra_rows)], ignore_index=True)
    translation.frame = trans_frame
    products.frame["product_category_name_english"] = products.frame["product_category_name"].map(
        known
    )


# (child table, child columns, parent table, parent columns), in dependency order.
ENFORCED_RELATIONSHIPS: tuple[tuple[str, tuple[str, ...], str, tuple[str, ...]], ...] = tuple(
    (table.name, fk.columns, fk.ref_table, fk.ref_columns)
    for table in ALL_TABLES
    for fk in table.foreign_keys
    if fk.enforced
)


def _quarantine_orphans(tables: dict[str, CleanTable], raw: dict[str, pd.DataFrame]) -> None:
    for child, columns, parent, parent_columns in ENFORCED_RELATIONSHIPS:
        clean = tables[child]
        parent_keys = set(
            tables[parent].frame[list(parent_columns)].itertuples(index=False, name=None)
        )
        child_keys = pd.Series(
            list(clean.frame[list(columns)].itertuples(index=False, name=None)),
            index=clean.frame.index,
        )
        orphan = ~child_keys.isin(parent_keys)
        if not orphan.any():
            continue
        col = _Collector(SPECS[child].table, raw[child].reset_index(drop=True))
        clean.frame = col.quarantine_rows(
            clean.frame,
            orphan,
            "ORPHAN_RECORD",
            _value_reason(f"{columns} not found in {parent}; value", child_keys),
        )
        clean.quarantine.extend(col.quarantine)
        for rule, n in col.audit.items():
            clean.audit[rule] = clean.audit.get(rule, 0) + n


def aggregate_zip_locations(geolocation: pd.DataFrame) -> pd.DataFrame:
    """One row per zip prefix: median coordinates and most common city/state.

    Only points inside Brazil are used. Ties for city/state are broken
    alphabetically so the result is deterministic.
    """
    inside = geolocation[geolocation["is_within_brazil"] == 1]
    if inside.empty:
        return pd.DataFrame(
            columns=["zip_code_prefix", "latitude", "longitude", "city", "state", "sample_count"]
        )
    grouped = inside.groupby("geolocation_zip_code_prefix", sort=True)
    coords = grouped.agg(
        latitude=("geolocation_lat", "median"),
        longitude=("geolocation_lng", "median"),
        sample_count=("geolocation_lat", "size"),
    )

    def mode(column: str) -> pd.Series:
        counts = (
            inside.dropna(subset=[column])
            .groupby(["geolocation_zip_code_prefix", column])
            .size()
            .reset_index(name="n")
            .sort_values(
                ["geolocation_zip_code_prefix", "n", column], ascending=[True, False, True]
            )
        )
        return counts.drop_duplicates("geolocation_zip_code_prefix").set_index(
            "geolocation_zip_code_prefix"
        )[column]

    result = coords.join(mode("geolocation_city").rename("city")).join(
        mode("geolocation_state").rename("state")
    )
    result.index.name = "zip_code_prefix"
    return result.reset_index()[
        ["zip_code_prefix", "latitude", "longitude", "city", "state", "sample_count"]
    ]


@dataclass(slots=True)
class StagingBuild:
    """All cleaned tables plus derived tables."""

    tables: dict[str, CleanTable]
    zip_locations: pd.DataFrame

    @property
    def issues(self) -> list[Issue]:
        return [i for t in self.tables.values() for i in t.issues]

    @property
    def quarantine(self) -> list[QuarantinedRecord]:
        return [q for t in self.tables.values() for q in t.quarantine]

    @property
    def audit_entries(self) -> list[AuditEntry]:
        return [a for t in self.tables.values() for a in t.audit_entries]

    @property
    def duplicate_groups(self) -> list[DuplicateGroup]:
        return [g for t in self.tables.values() for g in t.duplicate_groups]


def build_staging(raw: dict[str, pd.DataFrame]) -> StagingBuild:
    """Clean every table, then apply the cross-table rules."""
    tables = {t.name: clean_table(raw[t.name], t.name) for t in ALL_TABLES}
    _translate_categories(tables)
    _quarantine_orphans(tables, raw)
    zips = aggregate_zip_locations(tables["geolocation"].frame)
    return StagingBuild(tables=tables, zip_locations=zips)
