"""DDL for raw-layer tables, generated from the source contract.

Raw tables mirror the CSV files column-for-column, with the original column
names (including the source typos). Every value is stored as text exactly as
it appeared in the file, so the raw layer is a faithful, re-playable copy.
Typing happens in staging.

Each raw row also carries:

* ``_load_id``: the ``etl_load_log`` row that loaded it. Several loads of
  different file versions can coexist; staging reads the latest successful one.
* ``_record_number``: the 1-based data-record number in the source file.

Raw tables use the binary collation ``utf8mb4_bin`` so that comparisons are
exact: ``'são paulo'`` and ``'sao paulo'`` are different raw values. (The
MySQL default ``utf8mb4_0900_ai_ci`` is accent- and case-insensitive and would,
for example, over-count exact duplicates.)
"""

from __future__ import annotations

from olist_analytics.csv_reader import RAW_VARCHAR_LENGTH
from olist_analytics.db import quote_identifier
from olist_analytics.schemas import ALL_TABLES, ColumnType, TableSchema

RAW_META_COLUMNS: tuple[str, ...] = ("_load_id", "_record_number")
RAW_COLLATION = "utf8mb4_bin"


def raw_table_ddl(table: TableSchema, schema: str) -> str:
    """``CREATE TABLE IF NOT EXISTS`` statement for one raw table."""
    lines = [
        "    `_load_id` BIGINT UNSIGNED NOT NULL",
        "    `_record_number` INT UNSIGNED NOT NULL",
    ]
    for column in table.columns:
        sql_type = (
            "MEDIUMTEXT" if column.type is ColumnType.TEXT else f"VARCHAR({RAW_VARCHAR_LENGTH})"
        )
        lines.append(f"    {quote_identifier(column.name)} {sql_type} NOT NULL")
    lines.append("    PRIMARY KEY (`_load_id`, `_record_number`)")
    lines.append(
        f"    CONSTRAINT {quote_identifier('fk_raw_' + table.name + '_load')} "
        f"FOREIGN KEY (`_load_id`) REFERENCES {quote_identifier(schema)}.`etl_load_log` (`load_id`)"
    )
    body = ",\n".join(lines)
    comment = f"Raw copy of {table.file_name} (values exactly as in the source file)"
    return (
        f"CREATE TABLE IF NOT EXISTS {quote_identifier(schema)}.{quote_identifier(table.name)} (\n"
        f"{body}\n) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = {RAW_COLLATION}\n"
        f"  COMMENT = '{comment}'"
    )


def all_raw_table_ddl(schema: str) -> list[str]:
    """DDL for every raw table, in dependency order."""
    return [raw_table_ddl(table, schema) for table in ALL_TABLES]
