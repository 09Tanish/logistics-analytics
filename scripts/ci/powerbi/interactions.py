"""Write the clicks that desktop.ps1 tries in the report, and what must be on the page then.

    python scripts/ci/powerbi/interactions.py sample.json steps.json

The steps depend on each other: choose a customer state, take it along to another page,
add the filter of that page, go back, clear the state, click a bar. After each one the
cards must show the values that recalculate.py gives for the filters of that moment.

Names of pages, cards, filters and charts are read from ``powerbi/``, so they may change.
SYNTHETIC data only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

from inline_sample import PROJECT
from recalculate import Filter, Model, Value, build_model, recalculate
from validate import ValidationError, read_sample, round_half_up

FIRST, SECOND = "executive", "logistics"
VISIBLE = 5  # an open slicer shows about this many values without scrolling


class Report:
    """Names in the files of the report."""

    def __init__(self, project: Path) -> None:
        self.pages = project / "olist.Report" / "definition" / "pages"
        self.order: list[str] = _json(self.pages / "pages.json")["pageOrder"]
        model = project / "olist.SemanticModel" / "definition" / "tables" / "KPIs.tmdl"
        self.formats: dict[str, str] = dict(
            re.findall(
                r"^\tmeasure '([^']+)'(?:(?!^\tmeasure ).*\n)*?\t\tformatString: (.+)$",
                model.read_text(encoding="utf-8"),
                flags=re.M,
            )
        )

    def title(self, page: str) -> str:
        return str(_json(self.pages / page / "page.json")["displayName"])

    def visual(self, page: str, name: str) -> dict[str, Any]:
        return dict(_json(self.pages / page / "visuals" / name / "visual.json")["visual"])

    def visuals(self, page: str, kind: str) -> list[dict[str, Any]]:
        names = sorted(path.name for path in (self.pages / page / "visuals").iterdir())
        found = [self.visual(page, name) for name in names if name != "dataset"]
        return [visual for visual in found if visual["visualType"] == kind]

    def cards(self, page: str) -> list[tuple[str, str]]:
        """Measure and shown name of every card."""
        return [
            (field["field"]["Measure"]["Property"], field.get("displayName") or name)
            for visual in self.visuals(page, "cardVisual")
            for field in visual["query"]["queryState"]["Data"]["projections"]
            for name in [field["nativeQueryRef"]]
        ]


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def alt_text(visual: dict[str, Any]) -> str:
    """The end of the name that a visual has for a screen reader, and so for the test."""
    general = visual["visualContainerObjects"]["general"][0]["properties"]
    text = str(general["altText"]["expr"]["Literal"]["Value"])
    return text[1:-1].replace("''", "'")


def field_of(visual: dict[str, Any], role: str) -> str:
    (projection,) = visual["query"]["queryState"][role]["projections"]
    return str(projection["queryRef"])


def shown(value: Value, form: str) -> str:
    """A number as the ``formatString`` of the measure writes it."""
    if not isinstance(value, int | Decimal | Fraction) or not re.fullmatch(
        r"(#,)?0(\.0+)?%?", form
    ):
        raise ValidationError(f"Cannot write {value!r} as {form!r}")
    exact = Fraction(value) * (100 if form.endswith("%") else 1)
    digits = len(form.rstrip("%").partition(".")[2])
    number = round_half_up(Decimal(exact.numerator) / Decimal(exact.denominator), digits)
    return f"{number:{',' if '#,' in form else ''}.{digits}f}" + ("%" if form.endswith("%") else "")


def card_texts(report: Report, model: Model, page: str, filters: Sequence[Filter]) -> list[str]:
    """What a screen reader says for each card. Blank cards are left out."""
    values = recalculate(model, filters)
    texts = []
    for measure, label in report.cards(page):
        if values[measure] is not None and values[measure] != 0:
            texts.append(f"{label}, {shown(values[measure], report.formats[measure])} card")
    return texts


def build_steps(report: Report, model: Model) -> list[dict[str, Any]]:
    state_slicer = report.visual(FIRST, "filter_state")
    page_slicer = report.visual(SECOND, "filter_page")
    column = "Customer[Customer state]"
    page_table, page_name = field_of(page_slicer, "Values").split(".", 1)
    page_column = f"{page_table}[{page_name}]"
    chart = report.visuals(FIRST, "clusteredBarChart")[0]
    chart_table, chart_name = field_of(chart, "Category").split(".", 1)
    chart_column = f"{chart_table}[{chart_name}]"
    chart_measure = field_of(chart, "Y").split(".", 1)[1]

    # The first values are visible in an open slicer. The most cards must have a value.
    def choose(name: str, page: str, others: list[Filter]) -> Filter:
        values = sorted({row[name] for row in model.table(name.split("[")[0])})[:VISIBLE]
        options = [Filter(name, (value,)) for value in values]
        return max(options, key=lambda f: len(card_texts(report, model, page, [*others, f])))

    state = choose(column, SECOND, [])
    extra = choose(page_column, SECOND, [state])
    bars = {
        value: recalculate(model, [Filter(chart_column, (value,))])[chart_measure]
        for value in {row[chart_column] for row in model.table(chart_table)}
    }
    category, longest = max(bars.items(), key=lambda bar: bar[1] or 0)
    if not isinstance(longest, int | Decimal):
        raise ValidationError(f"{chart_measure} is not a number to find a bar with")
    bar, bar_name = Filter(chart_column, (category,)), f"{Decimal(longest).normalize():f}"

    def step(
        title: str, kind: str, visual: dict[str, Any], name: str, page: str, filters: list[Filter]
    ) -> dict[str, Any]:
        position = f"Page {report.order.index(page) + 1} of {len(report.order)}"
        return {
            "title": title,
            "kind": kind,
            "visual": alt_text(visual),
            "name": name,
            "expect": [position, *card_texts(report, model, page, filters)],
        }

    state_name, extra_name = state.values[0], extra.values[0]
    first, second = report.title(FIRST), report.title(SECOND)
    steps = [
        step(f"choose {column} {state_name}", "slicer", state_slicer, state_name, FIRST, [state]),
        step(
            f"go to {second}, {state_name} must stay",
            "page",
            report.visual(FIRST, "navigation"),
            second,
            SECOND,
            [state],
        ),
        step(
            f"choose {page_column} {extra_name}",
            "slicer",
            page_slicer,
            extra_name,
            SECOND,
            [state, extra],
        ),
        step(
            f"go back to {first}, only {state_name} must stay",
            "page",
            report.visual(SECOND, "navigation"),
            first,
            FIRST,
            [state],
        ),
        step(f"clear {state_name}", "slicer", state_slicer, state_name, FIRST, []),
        step(f"click the bar {category}", "bar", chart, bar_name, FIRST, [bar]),
    ]
    # A click without any effect must not pass.
    texts = [card_texts(report, model, FIRST, []), *(item["expect"] for item in steps)]
    for item, earlier, later in zip(steps, texts, texts[1:], strict=False):
        if len(set(later[1:]) - set(earlier)) < 2:
            raise ValidationError(f"{item['title']}: too few cards change")
    return steps


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the clicks to try (synthetic data).")
    parser.add_argument("sample", type=Path, help="JSON file of export_sample.py")
    parser.add_argument("output", type=Path, help="JSON file to write")
    args = parser.parse_args(argv)
    try:
        steps = build_steps(Report(PROJECT), build_model(read_sample(args.sample)))
    except (OSError, ValueError, KeyError, ValidationError) as exc:
        print(f"interactions: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(steps, ensure_ascii=False, indent=1) + "\n"
    args.output.write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote {args.output.name}: {len(steps)} steps")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
