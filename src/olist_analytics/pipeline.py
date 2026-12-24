"""Command-line entry point for the data-engineering pipeline.

    olist-pipeline init-db                      create raw + staging audit tables
    olist-pipeline profile   [--source DIR]     profile the CSV files (no database)
    olist-pipeline ingest    [--source DIR]     load CSVs into the raw layer
    olist-pipeline stage                        rebuild staging from the latest raw loads
    olist-pipeline warehouse                    rebuild the star schema and the KPI views
    olist-pipeline quality                      run all data-quality checks + report
    olist-pipeline run       [--source DIR]     init-db, ingest, stage, warehouse, quality

``--sample`` uses the committed SYNTHETIC sample instead of the real data
folder and requires ``--schema-prefix`` (normally ``olist_test``), so
synthetic data can never land in the real schemas.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from olist_analytics.config import ConfigError, Settings, load_settings
from olist_analytics.dataset_identity import DatasetIdentityError, identify_dataset
from olist_analytics.logging_utils import configure_logging, get_logger

log = get_logger(__name__)

COMMANDS = ("init-db", "profile", "ingest", "stage", "warehouse", "quality", "run")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="olist-pipeline", description="Olist data-engineering pipeline."
    )
    parser.add_argument("command", choices=COMMANDS)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--source", type=Path, help="Folder with the nine CSV files.")
    source.add_argument(
        "--sample", action="store_true", help="Use the committed SYNTHETIC sample data."
    )
    parser.add_argument(
        "--schema-prefix",
        help="Use <prefix>_raw / _staging / _warehouse instead of the configured schemas.",
    )
    parser.add_argument("--reports", type=Path, help="Report folder (default: OLIST_REPORTS_DIR).")
    parser.add_argument(
        "--max-reject-ratio",
        type=float,
        default=0.01,
        help="Refuse a file if more than this share of records is malformed (default 0.01).",
    )
    return parser


def _source_dir(settings: Settings, args: argparse.Namespace) -> Path:
    if args.sample:
        return settings.sample_data_dir
    return args.source or settings.raw_data_dir


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    configure_logging(settings.log_level)

    if args.sample and not args.schema_prefix and args.command != "profile":
        print(
            "--sample requires --schema-prefix (e.g. --schema-prefix olist_test) so that "
            "synthetic data never mixes with real data.",
            file=sys.stderr,
        )
        return 2
    if args.command in ("ingest", "run"):
        try:
            identity = identify_dataset(_source_dir(settings, args))
        except DatasetIdentityError as exc:
            print(f"Source data refused: {exc}", file=sys.stderr)
            return 2
        if identity.is_synthetic and not args.schema_prefix:
            print(
                "The source folder holds SYNTHETIC data; loading it requires --schema-prefix "
                "(e.g. --schema-prefix olist_test) so it never lands in the real schemas.",
                file=sys.stderr,
            )
            return 2
    if args.schema_prefix:
        try:
            settings = replace(settings, db=settings.db.with_schema_prefix(args.schema_prefix))
        except ConfigError as exc:
            print(f"Configuration error: {exc}", file=sys.stderr)
            return 2
    reports_dir: Path = args.reports or settings.reports_dir
    source = _source_dir(settings, args)

    # Imported lazily so `profile` works without a database driver configured.
    from olist_analytics.profiling import profile_directory, write_profile

    try:
        if args.command == "profile":
            stem = "profiling_report_synthetic" if args.sample else "profiling_report"
            paths = write_profile(profile_directory(source), reports_dir, stem)
            log.info("Profiling report: %s", ", ".join(str(p) for p in paths))
            return 0
        return _run_db_command(args.command, settings, source, reports_dir, args)
    except Exception as exc:
        log.error("%s failed: %s", args.command, exc)
        return 1


def _run_db_command(
    command: str, settings: Settings, source: Path, reports_dir: Path, args: argparse.Namespace
) -> int:
    from olist_analytics.db import make_engine
    from olist_analytics.ingestion import ingest_directory, init_raw_layer
    from olist_analytics.quality import run_quality, write_report
    from olist_analytics.staging import init_staging_audit, run_staging
    from olist_analytics.warehouse import run_warehouse

    engine = make_engine(settings)
    db = settings.db
    root = settings.project_root
    try:
        if command in ("init-db", "run"):
            init_raw_layer(engine, db, root)
            init_staging_audit(engine, db, root)
        if command in ("ingest", "run"):
            init_raw_layer(engine, db, root)
            ingest_directory(
                engine, db, source, args.max_reject_ratio, allow_synthetic=bool(args.schema_prefix)
            )
        if command in ("stage", "run"):
            run_staging(engine, db, root)
        if command in ("warehouse", "run"):
            run_warehouse(engine, db, root)
        if command in ("quality", "run"):
            init_staging_audit(engine, db, root)
            report = run_quality(engine, db)
            stem = "data_quality_report_synthetic" if report.is_synthetic else "data_quality_report"
            paths = write_report(report, reports_dir, stem)
            log.info("Data quality report: %s", ", ".join(str(p) for p in paths))
            if not report.ok:
                log.error("Data quality FAILED: %d failed checks", report.summary["failed"])
                return 3
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
