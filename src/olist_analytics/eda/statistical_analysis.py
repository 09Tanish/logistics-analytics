"""Statistics that the analysis shares. Missing values are always left out, never filled.

Most measures here are skewed (money, days), so comparisons use ranks: they need no
normal distribution and one extreme order cannot decide them.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd
from scipy import stats

ALPHA = 0.05
# Smallest effect that is worth reporting. With 100,000 orders almost any difference is
# "significant", so a small p-value alone says little.
MIN_EFFECT = {"Cliff's delta": 0.147, "Spearman's rho": 0.1, "Cramér's V": 0.1, "Kendall's tau": 0}
MIN_ROWS = 8  # fewer values than this are not tested
SUPPORTED, NEGLIGIBLE, NOT_FOUND, UNTESTED = (
    "supported",
    "too small to matter",
    "not found",
    "too little data",
)


@dataclass(frozen=True, slots=True)
class TestResult:
    """One question put to the data."""

    __test__ = False  # not a test class for pytest

    name: str
    question: str
    measure: str
    effect: float
    p_value: float
    rows: int
    adjusted_p: float = float("nan")

    @property
    def verdict(self) -> str:
        if np.isnan(self.effect) or np.isnan(self.p_value):
            return UNTESTED
        p_value = self.p_value if np.isnan(self.adjusted_p) else self.adjusted_p
        if p_value >= ALPHA:
            return NOT_FOUND
        return SUPPORTED if abs(self.effect) >= MIN_EFFECT[self.measure] else NEGLIGIBLE


# ---------------------------------------------------------------- description
def describe(values: Mapping[str, pd.Series]) -> pd.DataFrame:
    """Position, spread and shape of each measure."""
    rows = []
    for name, series in values.items():
        known = series.dropna().astype(float)
        quartiles = known.quantile([0.25, 0.5, 0.75, 0.95]) if len(known) else [np.nan] * 4
        rows.append(
            (
                name,
                len(known),
                int(series.isna().sum()),
                known.mean(),
                known.std(),
                known.min(),
                *quartiles,
                known.max(),
                known.skew(),
            )
        )
    columns = [
        "measure",
        "n",
        "missing",
        "mean",
        "std",
        "min",
        "q25",
        "median",
        "q75",
        "p95",
        "max",
        "skew",
    ]
    return pd.DataFrame(rows, columns=columns)


def shape(skew: float) -> str:
    """The skewness in words."""
    if np.isnan(skew):
        return "unknown"
    if abs(skew) < 0.5:
        return "roughly symmetric"
    side = "right" if skew > 0 else "left"
    return f"{'strongly' if abs(skew) >= 1 else 'moderately'} skewed to the {side}"


# ---------------------------------------------------------------- outliers
@dataclass(frozen=True, slots=True)
class Outliers:
    measure: str
    scale: str
    low: float
    high: float
    below: int
    above: int
    rows: int


def find_outliers(name: str, series: pd.Series) -> Outliers:
    """Tukey's rule: more than 1.5 interquartile ranges outside the middle half.

    The rule expects a symmetric distribution. For positive values that are strongly
    skewed to the right it therefore works on their logarithms. Otherwise it would call
    a large part of ordinary high prices outliers.
    """
    known = series.dropna().astype(float)
    if known.empty:
        return Outliers(name, "linear", np.nan, np.nan, 0, 0, 0)
    logarithmic = bool(known.min() > 0 and known.skew() >= 1)
    scaled = np.log(known) if logarithmic else known
    q25, q75 = scaled.quantile(0.25), scaled.quantile(0.75)
    low, high = q25 - 1.5 * (q75 - q25), q75 + 1.5 * (q75 - q25)
    return Outliers(
        name,
        "logarithmic" if logarithmic else "linear",
        float(np.exp(low)) if logarithmic else float(low),
        float(np.exp(high)) if logarithmic else float(high),
        int((scaled < low).sum()),
        int((scaled > high).sum()),
        len(known),
    )


# ---------------------------------------------------------------- shares
def wilson_interval(successes: pd.Series, totals: pd.Series) -> pd.DataFrame:
    """95 % interval of a share, which stays within 0 to 1 also for few rows."""
    z = float(stats.norm.ppf(1 - ALPHA / 2))
    n = totals.astype(float).where(totals > 0)
    share = successes / n
    middle = (share + z**2 / (2 * n)) / (1 + z**2 / n)
    half = z / (1 + z**2 / n) * np.sqrt(share * (1 - share) / n + z**2 / (4 * n**2))
    return pd.DataFrame({"low": (middle - half).clip(0, 1), "high": (middle + half).clip(0, 1)})


def gini(values: pd.Series) -> float:
    """0 if everyone has the same, close to 1 if one has everything."""
    ordered = np.sort(values.dropna().to_numpy(dtype=float))
    if ordered.size == 0 or ordered.sum() <= 0:
        return float("nan")
    ranks = np.arange(1, ordered.size + 1)
    n = ordered.size
    return float((2 * (ranks * ordered).sum() / ordered.sum() - (n + 1)) / n)


def top_share(values: pd.Series, part: float) -> float:
    """Share of the total that the largest ``part`` of the values holds (at least one)."""
    ordered = values.dropna().sort_values(ascending=False)
    total = ordered.sum()
    if not total > 0:
        return float("nan")
    return float(ordered.head(max(1, round(len(ordered) * part))).sum() / total)


# ---------------------------------------------------------------- tests
def compare_groups(name: str, question: str, first: pd.Series, second: pd.Series) -> TestResult:
    """Do values of ``first`` tend to be larger than those of ``second``? (Mann-Whitney)

    Cliff's delta: the chance that a value of ``first`` is larger, minus the chance that
    it is smaller.
    """
    a, b = first.dropna(), second.dropna()
    effect = p_value = float("nan")
    if min(len(a), len(b)) >= MIN_ROWS:
        result = stats.mannwhitneyu(a, b, alternative="two-sided", method="asymptotic")
        effect = float(2 * result.statistic / (len(a) * len(b)) - 1)
        p_value = float(result.pvalue)
    return TestResult(name, question, "Cliff's delta", effect, p_value, len(a) + len(b))


def correlate(name: str, question: str, first: pd.Series, second: pd.Series) -> TestResult:
    """Do two measures rise together? (Spearman's rank correlation)"""
    pairs = pd.DataFrame({"a": first, "b": second}).dropna()
    effect = p_value = float("nan")
    if len(pairs) >= MIN_ROWS and pairs["a"].nunique() > 1 and pairs["b"].nunique() > 1:
        result = stats.spearmanr(pairs["a"], pairs["b"])
        effect, p_value = float(result.statistic), float(result.pvalue)
    return TestResult(name, question, "Spearman's rho", effect, p_value, len(pairs))


def compare_shares(name: str, question: str, successes: pd.Series, totals: pd.Series) -> TestResult:
    """Do groups differ in a share? (chi-squared test; pass only groups that are large enough)"""
    table = np.column_stack([successes, totals - successes]).astype(float)
    effect = p_value = float("nan")
    if len(table) > 1 and (table.sum(axis=0) > 0).all():
        result = stats.chi2_contingency(table, correction=False)
        effect, p_value = float(np.sqrt(result.statistic / table.sum())), float(result.pvalue)
    return TestResult(name, question, "Cramér's V", effect, p_value, int(table.sum()))


@dataclass(frozen=True, slots=True)
class Trend:
    """Straight-line change per step, from the median of all pairwise slopes (Theil-Sen)."""

    test: TestResult
    slope: float
    low: float
    high: float


def find_trend(name: str, question: str, series: pd.Series) -> Trend:
    """Does a time series mostly rise or fall? (Kendall's tau against time)"""
    values = series.astype(float).to_numpy()
    steps = np.arange(len(values), dtype=float)
    known = ~np.isnan(values)
    test = TestResult(name, question, "Kendall's tau", np.nan, np.nan, int(known.sum()))
    if known.sum() < MIN_ROWS or np.unique(values[known]).size < 2:
        return Trend(test, np.nan, np.nan, np.nan)
    tau = stats.kendalltau(steps[known], values[known])
    line = stats.theilslopes(values[known], steps[known])
    test = replace(test, effect=float(tau.statistic), p_value=float(tau.pvalue))
    return Trend(test, float(line.slope), float(line.low_slope), float(line.high_slope))


def adjust(tests: Sequence[TestResult]) -> list[TestResult]:
    """Holm's correction: many questions find something by chance, so each needs more proof."""
    known = sorted(
        (i for i, test in enumerate(tests) if not np.isnan(test.p_value)),
        key=lambda i: tests[i].p_value,
    )
    adjusted, highest = list(tests), 0.0
    for rank, i in enumerate(known):
        highest = max(highest, min(1.0, tests[i].p_value * (len(known) - rank)))
        adjusted[i] = replace(tests[i], adjusted_p=highest)
    return adjusted


def correlation_matrix(measures: Mapping[str, pd.Series]) -> pd.DataFrame:
    """Spearman's rank correlation of every pair, each on the rows where both are known."""
    return pd.DataFrame(dict(measures)).corr(method="spearman", min_periods=MIN_ROWS)
