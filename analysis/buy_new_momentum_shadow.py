"""
BUY NEW Momentum Selection — Shadow Mode.

This module evaluates an independent momentum-based BUY NEW candidate
selection method. It is deliberately not imported by, or wired into, the
production decision pipeline.

Input contract
--------------
One row per candidate and decision date, with these precomputed fields:

    decision_date : decision-date identifier
    ticker        : security identifier
    traded_value  : average traded dollar value, in currency units
    atr_pct       : ATR14 / price * 100, expressed as percentage points
    above200      : price is above SMA200
    trend         : SMA50 is above SMA200
    momentum      : 120-session return, skipping the latest 20 sessions
    volatility    : the exact volatility measure used by the validated
                    research comparison

The volatility calculation is intentionally not recreated here: the
research feature definition must be carried through unchanged by the caller.
The module fails closed on missing eligibility inputs and leaves candidates
with missing/invalid volatility eligible-but-unranked, with an explicit
ranking status.

No production decisions, Investment Score, sizing, allocation, or trade
instructions are changed by this module.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pandas as pd


ADAPTER_NAME = "buy_new_momentum_shadow"
ADAPTER_VERSION = "0.1.0"

MIN_TRADED_VALUE = 1_000_000.0
MAX_ATR_PCT = 5.0

REQUIRED_COLUMNS = (
    "decision_date",
    "ticker",
    "traded_value",
    "atr_pct",
    "above200",
    "trend",
    "momentum",
    "volatility",
)


def _as_numeric(series: pd.Series) -> pd.Series:
    """Convert a feature series to numeric without imputing missing values."""
    return pd.to_numeric(series, errors="coerce")


def _as_boolean(series: pd.Series) -> pd.Series:
    """Parse common boolean representations; unknown values remain False."""
    truthy = {True, 1, "1", "TRUE", "T", "YES", "Y"}
    normalised = series.map(
        lambda value: value.strip().upper()
        if isinstance(value, str)
        else value
    )
    return normalised.map(lambda value: value in truthy).fillna(False).astype(bool)


def _capacity_for_date(
    max_selections: int | Mapping[Any, int] | None,
    decision_date: Any,
) -> int | None:
    """Resolve a common or date-specific daily selection capacity."""
    if max_selections is None:
        return None

    if isinstance(max_selections, Mapping):
        value = max_selections.get(decision_date)
        if value is None:
            return 0
    else:
        value = max_selections

    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("Selection capacities must be non-negative integers.")

    return value


def rank_buy_new_momentum_shadow(
    candidates: pd.DataFrame,
    *,
    max_selections: int | Mapping[Any, int] | None = None,
) -> pd.DataFrame:
    """
    Annotate candidates with shadow eligibility, scores, ranks and selections.

    Eligibility:
      * traded_value >= $1,000,000
      * atr_pct <= 5.0
      * above200 is true
      * trend is true (SMA50 > SMA200)
      * momentum > 0

    Ranking is performed independently within each decision_date:
      * percentile rank of momentum
      * percentile rank of momentum / volatility
      * arithmetic mean of those two percentile ranks

    Relative strength, near-high restrictions, cooldowns and deterioration
    penalties are deliberately absent. A daily capacity may be supplied as
    one integer or as a mapping from decision_date to integer capacity.
    """
    if not isinstance(candidates, pd.DataFrame):
        raise TypeError("candidates must be a pandas DataFrame")

    if candidates.empty:
        empty = candidates.copy()
        for column in (
            "BNM_Liquidity_Pass",
            "BNM_ATR_Pass",
            "BNM_Above_SMA200",
            "BNM_Trend_Pass",
            "BNM_Positive_Momentum",
            "BNM_Eligible",
            "BNM_Eligibility_Reason",
            "BNM_Momentum_Volatility",
            "BNM_Momentum_Rank",
            "BNM_Momentum_Volatility_Rank",
            "BNM_Combined_Score",
            "BNM_Ranking_Status",
            "BNM_Shadow_Rank",
            "BNM_Shadow_Selected",
        ):
            empty[column] = pd.Series(dtype="object")
        return empty

    missing = [column for column in REQUIRED_COLUMNS if column not in candidates]
    if missing:
        raise ValueError(
            "Missing required BUY NEW momentum shadow columns: "
            + ", ".join(missing)
        )

    result = candidates.copy().reset_index(drop=True)

    if result["decision_date"].isna().any():
        raise ValueError("decision_date must be populated for every candidate")

    result["ticker"] = result["ticker"].astype("string").str.strip().str.upper()
    if result["ticker"].isna().any() or result["ticker"].eq("").any():
        raise ValueError("ticker must be populated for every candidate")

    traded_value = _as_numeric(result["traded_value"])
    atr_pct = _as_numeric(result["atr_pct"])
    momentum = _as_numeric(result["momentum"])
    volatility = _as_numeric(result["volatility"])

    result["BNM_Liquidity_Pass"] = (
        traded_value.notna() & traded_value.ge(MIN_TRADED_VALUE)
    )
    result["BNM_ATR_Pass"] = atr_pct.notna() & atr_pct.le(MAX_ATR_PCT)
    result["BNM_Above_SMA200"] = _as_boolean(result["above200"])
    result["BNM_Trend_Pass"] = _as_boolean(result["trend"])
    result["BNM_Positive_Momentum"] = momentum.notna() & momentum.gt(0)

    pass_columns = (
        "BNM_Liquidity_Pass",
        "BNM_ATR_Pass",
        "BNM_Above_SMA200",
        "BNM_Trend_Pass",
        "BNM_Positive_Momentum",
    )
    result["BNM_Eligible"] = result[list(pass_columns)].all(axis=1)

    reason_labels = {
        "BNM_Liquidity_Pass": "LIQUIDITY_BELOW_MINIMUM_OR_MISSING",
        "BNM_ATR_Pass": "ATR_ABOVE_MAXIMUM_OR_MISSING",
        "BNM_Above_SMA200": "PRICE_NOT_ABOVE_SMA200_OR_MISSING",
        "BNM_Trend_Pass": "SMA50_NOT_ABOVE_SMA200_OR_MISSING",
        "BNM_Positive_Momentum": "NON_POSITIVE_OR_MISSING_MOMENTUM",
    }

    def eligibility_reason(row: pd.Series) -> str:
        failures = [
            reason
            for column, reason in reason_labels.items()
            if not bool(row[column])
        ]
        return ";".join(failures) if failures else "PASS"

    result["BNM_Eligibility_Reason"] = result.apply(
        eligibility_reason, axis=1
    )

    valid_volatility = volatility.notna() & volatility.gt(0)
    result["BNM_Momentum_Volatility"] = (
        momentum.div(volatility).where(valid_volatility)
    )

    result["BNM_Momentum_Rank"] = float("nan")
    result["BNM_Momentum_Volatility_Rank"] = float("nan")
    result["BNM_Combined_Score"] = float("nan")
    result["BNM_Ranking_Status"] = "NOT_ELIGIBLE"
    result["BNM_Shadow_Rank"] = pd.Series([pd.NA] * len(result), dtype="Int64")
    result["BNM_Shadow_Selected"] = False

    rankable = result["BNM_Eligible"] & valid_volatility
    result.loc[
        result["BNM_Eligible"] & ~valid_volatility,
        "BNM_Ranking_Status",
    ] = "MISSING_OR_NON_POSITIVE_VOLATILITY"

    result.loc[rankable, "BNM_Ranking_Status"] = "RANKED"

    for _, group in result.loc[rankable].groupby(
        "decision_date", sort=False, dropna=False
    ):
        idx = group.index
        momentum_rank = momentum.loc[idx].rank(pct=True, method="average")
        momentum_volatility_rank = (
            result.loc[idx, "BNM_Momentum_Volatility"]
            .rank(pct=True, method="average")
        )

        result.loc[idx, "BNM_Momentum_Rank"] = momentum_rank
        result.loc[
            idx, "BNM_Momentum_Volatility_Rank"
        ] = momentum_volatility_rank
        result.loc[idx, "BNM_Combined_Score"] = (
            momentum_rank + momentum_volatility_rank
        ) / 2.0

        ordered = (
            result.loc[idx]
            .sort_values(
                ["BNM_Combined_Score", "ticker"],
                ascending=[False, True],
                kind="mergesort",
            )
        )
        result.loc[ordered.index, "BNM_Shadow_Rank"] = range(
            1, len(ordered) + 1
        )

        capacity = _capacity_for_date(max_selections, group["decision_date"].iloc[0])
        selected_index = (
            ordered.index if capacity is None else ordered.index[:capacity]
        )
        result.loc[selected_index, "BNM_Shadow_Selected"] = True

    return result


__all__ = [
    "ADAPTER_NAME",
    "ADAPTER_VERSION",
    "MAX_ATR_PCT",
    "MIN_TRADED_VALUE",
    "REQUIRED_COLUMNS",
    "rank_buy_new_momentum_shadow",
]
