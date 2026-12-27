"""``olist-eda``: explore the warehouse and write a report, insights and charts.

    olist-eda                                  # the original data, on your computer
    olist-eda --schema-prefix olist_test       # the synthetic sample

It reads the warehouse with the read-only account (``OLIST_DB_BI_USER``) and changes
nothing in the database. The names of the files say which data they describe:

    eda_report_<data>.md, eda_insights_<data>.md, eda_charts_<data>/*.png,
    eda_interactive_<data>.html          with <data> = "synthetic" or "original"

Exit codes: 0 done, 1 the analysis could not run, 2 wrong configuration.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from sqlalchemy.exc import DBAPIError

from olist_analytics.config import ConfigError, load_settings
from olist_analytics.db import is_not_found, make_engine
from olist_analytics.eda.data_loader import Dataset, load_dataset
from olist_analytics.eda.insights_generator import gather
from olist_analytics.eda.reconciliation import reconcile
from olist_analytics.eda.report import render_insights, render_report
from olist_analytics.eda.visualizations import save_charts, write_interactive
from olist_analytics.kpi_export import ExportError, bi_settings, checked_run
from olist_analytics.logging_utils import configure_logging, get_logger

log = get_logger(__name__)

DEFAULT_MIN_DELIVERIES = 10


class AnalysisError(RuntimeError):
    """The data does not allow a trustworthy report."""


def write_analysis(data: Dataset, folder: Path, min_deliveries: int) -> list[Path]:
    """Analyse ``data`` and write every file into ``folder``.

    Raises:
        AnalysisError: there are no orders, or the rows do not add up to the KPI views.
            Nothing is written then.
    """
    if data.orders.empty:
        raise AnalysisError("The warehouse has no orders.")
    reconciled = reconcile(data)
    wrong = [f"{r.view}: {', '.join(r.differences)}" for r in reconciled if r.differences]
    if wrong:
        raise AnalysisError("The loaded rows differ from the KPI views. " + "; ".join(wrong))
    kind = "synthetic" if data.is_synthetic else "original"
    report, insights = (folder / f"eda_{name}_{kind}.md" for name in ("report", "insights"))
    charts, interactive = folder / f"eda_charts_{kind}", folder / f"eda_interactive_{kind}.html"
    evidence = gather(data, min_deliveries)
    texts = {
        report: render_report(evidence, reconciled, charts.name),
        insights: render_insights(evidence, report.name),
    }
    folder.mkdir(parents=True, exist_ok=True)
    pictures = save_charts(evidence, charts)
    write_interactive(evidence, interactive)
    for path, text in texts.items():
        path.write_text(text, encoding="utf-8", newline="\n")
    return [report, insights, interactive, *pictures]


def _positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="olist-eda",
        description="Explore the warehouse: report, insights and charts. Changes no data.",
    )
    parser.add_argument(
        "--schema-prefix", help="Schemas to read, for example olist_test for the sample."
    )
    parser.add_argument(
        "--output", type=Path, help="Output folder (default: OLIST_REPORTS_DIR, git-ignored)."
    )
    parser.add_argument(
        "--min-deliveries",
        type=_positive,
        default=DEFAULT_MIN_DELIVERIES,
        help="Compare only states and sellers with this many deliveries (default: %(default)s).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        settings = load_settings()
        if args.schema_prefix:
            settings = replace(settings, db=settings.db.with_schema_prefix(args.schema_prefix))
        reader = bi_settings(settings)
    except (ConfigError, ExportError) as exc:
        print(f"olist-eda: {exc}", file=sys.stderr)
        return 2
    configure_logging(settings.log_level)
    pipeline, bi = make_engine(settings), make_engine(reader)
    try:
        with pipeline.connect() as conn:
            run = checked_run(conn, settings.db, synthetic_only=False)
        with bi.connect() as conn:
            data = load_dataset(conn, reader.db, is_synthetic=run.is_synthetic)
        with pipeline.connect() as conn:
            if checked_run(conn, settings.db, synthetic_only=False) != run:
                raise ExportError("Another pipeline run finished meanwhile. Try again.")
        paths = write_analysis(data, args.output or settings.reports_dir, args.min_deliveries)
    except (ExportError, AnalysisError, OSError) as exc:
        print(f"olist-eda: {exc}", file=sys.stderr)
        return 1
    except DBAPIError as exc:
        hint = " Run olist-pipeline first." if is_not_found(exc) else ""
        print(f"olist-eda: database error: {exc.orig}{hint}", file=sys.stderr)
        return 1
    finally:
        pipeline.dispose()
        bi.dispose()
    kind = "SYNTHETIC sample (no real findings)" if data.is_synthetic else "original data"
    print(f"Analysis of the {kind}: {paths[0]}, {paths[1].name} and {len(paths) - 3} charts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
