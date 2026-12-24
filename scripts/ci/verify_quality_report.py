"""Verify a data-quality report built from the SYNTHETIC sample.

    python scripts/ci/verify_quality_report.py REPORT_DIR [--label "TiDB 8.5"]

Passes only if the full catalogue ran (156 checks, each exactly once), none
failed, and the Markdown and JSON reports are byte-identical to the committed
ones in ``docs/reports``. Every engine must therefore find the same thing.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from olist_analytics.quality import all_checks

EXPECTED_CHECKS = 156
STEM = "data_quality_report_synthetic"
COMMITTED = Path(__file__).resolve().parents[2] / "docs" / "reports"


def problems(report_dir: Path, committed: Path = COMMITTED) -> list[str]:
    """Everything that is wrong with the report; empty if it is as expected."""
    path = report_dir / f"{STEM}.json"
    if not path.is_file():
        return [f"{path} does not exist"]
    report = json.loads(path.read_text(encoding="utf-8"))
    found: list[str] = []
    if not str(report["dataset"]).startswith("SYNTHETIC"):
        found.append(f"dataset is {report['dataset']!r}, not synthetic")
    ran = [result["check_id"] for result in report["results"]]
    if len(ran) != EXPECTED_CHECKS or report["summary"]["total"] != EXPECTED_CHECKS:
        found.append(f"{len(ran)} checks ran, expected {EXPECTED_CHECKS}")
    if sorted(ran) != sorted(check.check_id for check in all_checks()):
        found.append("the checks that ran differ from the catalogue")
    failed = [r["check_id"] for r in report["results"] if r["status"] == "failed"]
    if failed or report["summary"]["failed"]:
        found.append(f"failed checks: {', '.join(failed) or report['summary']['failed']}")
    for suffix in (".md", ".json"):
        name = STEM + suffix
        if (report_dir / name).read_bytes() != (committed / name).read_bytes():
            found.append(f"{name} differs from the committed report")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify a synthetic data-quality report.")
    parser.add_argument("report_dir", type=Path)
    parser.add_argument("--label", default="database", help="Engine name for the summary")
    args = parser.parse_args(argv)
    found = problems(args.report_dir)
    if found:
        print(f"{args.label}: data-quality verification FAILED", file=sys.stderr)
        for problem in found:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    path = args.report_dir / f"{STEM}.json"
    s = json.loads(path.read_text(encoding="utf-8"))["summary"]
    line = (
        f"{args.label}: {s['total']} checks, {s['passed']} passed, {s['failed']} failed, "
        f"{s['warnings']} warnings (synthetic data; identical to the committed report)"
    )
    print(line)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as handle:
            handle.write(f"{line}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
