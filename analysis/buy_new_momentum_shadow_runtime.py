"""Full-universe BUY NEW momentum shadow evaluation (diagnostic only)."""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from analysis.growth import score_growth
from analysis.quality import score_quality
from data.fundamentals import get_fundamentals

MIN_INVESTMENT_SCORE = 75
MIN_TRADED_VALUE = 1_000_000.0
MAX_ATR_PCT = 5.0


def _features(raw):
    """Match the research feature definitions; no fallback imputation."""
    if raw is None or raw.empty:
        return None
    required = {"Close", "High", "Low", "Volume"}
    if not required.issubset(raw.columns) or len(raw) < 210:
        return None

    raw_close = pd.to_numeric(raw["Close"], errors="coerce")
    high = pd.to_numeric(raw["High"], errors="coerce")
    low = pd.to_numeric(raw["Low"], errors="coerce")
    volume = pd.to_numeric(raw["Volume"], errors="coerce")
    adjusted = pd.to_numeric(
        raw["Adj Close"] if "Adj Close" in raw.columns else raw["Close"],
        errors="coerce",
    )

    previous_close = raw_close.shift(1)
    true_range = pd.concat(
        [high - low, (high - previous_close).abs(),
         (low - previous_close).abs()], axis=1
    ).max(axis=1)
    atr = true_range.rolling(14, min_periods=14).mean()
    sma50 = adjusted.rolling(50, min_periods=50).mean()
    sma200 = adjusted.rolling(200, min_periods=200).mean()
    momentum = adjusted.shift(20).div(adjusted.shift(140)).sub(1)
    volatility = adjusted.pct_change().rolling(
        120, min_periods=80
    ).std() * np.sqrt(252)
    traded_value = raw_close.mul(volume).rolling(
        20, min_periods=15
    ).mean()
    atr_pct = atr.div(raw_close).mul(100)

    i = len(raw) - 1
    date = pd.Timestamp(raw.index[i]).date()
    return {
        "decision_date": str(date),
        "traded_value": traded_value.iloc[i],
        "atr_pct": atr_pct.iloc[i],
        "above200": bool(adjusted.iloc[i] > sma200.iloc[i])
        if pd.notna(sma200.iloc[i]) else False,
        "trend": bool(sma50.iloc[i] > sma200.iloc[i])
        if pd.notna(sma50.iloc[i]) and pd.notna(sma200.iloc[i]) else False,
        "momentum": momentum.iloc[i],
        "volatility": volatility.iloc[i],
        "price": raw_close.iloc[i],
    }


def build_buy_new_momentum_shadow(candidates, calibrated_weights):
    """Score eligible full-universe candidates, enforce score floor, then rank."""
    weights = (
        float(calibrated_weights["Technical Weight"]),
        float(calibrated_weights["Quality Weight"]),
        float(calibrated_weights["Growth Weight"]),
    )
    rows = []
    for candidate in candidates:
        ticker = str(candidate.get("Ticker", "")).strip().upper()
        features = _features(candidate.get("Raw df"))
        if not ticker or features is None:
            continue
        row = {"Ticker": ticker, **features}
        row["Technical Score"] = candidate.get(
            "Score Result", {}
        ).get("Technical Score", 0)

        gates = {
            "Liquidity Pass": pd.notna(row["traded_value"])
            and row["traded_value"] >= MIN_TRADED_VALUE,
            "ATR Pass": pd.notna(row["atr_pct"])
            and row["atr_pct"] <= MAX_ATR_PCT,
            "Above SMA200": row["above200"],
            "Trend Pass": row["trend"],
            "Positive Momentum": pd.notna(row["momentum"])
            and row["momentum"] > 0,
        }
        row.update(gates)
        row["BNM_Eligible"] = all(gates.values())
        row["Eligibility Reason"] = ";".join(
            key.upper().replace(" ", "_")
            for key, passed in gates.items() if not passed
        ) or "PASS"
        row["Quality Score"] = np.nan
        row["Growth Score"] = np.nan
        row["Investment Score"] = np.nan
        row["Investment Score Pass"] = False
        row["Scoring Status"] = "NOT_ELIGIBLE"

        if row["BNM_Eligible"]:
            try:
                fundamentals = get_fundamentals(ticker)
                if isinstance(fundamentals, dict):
                    fundamentals = {
                        key: value
                        for key, value in fundamentals.items()
                        if value is not None
                    }
                quality, _ = score_quality(fundamentals)
                growth = score_growth(fundamentals)["Growth Score"]
                score = round(
                    (row["Technical Score"] * weights[0]
                     + quality * weights[1]
                     + growth * weights[2]) * 1.15
                )
                score = min(score, 100)
                row["Quality Score"] = quality
                row["Growth Score"] = growth
                row["Investment Score"] = score
                row["Investment Score Pass"] = score >= MIN_INVESTMENT_SCORE
                row["Scoring Status"] = (
                    "SCORED_PASS" if score >= MIN_INVESTMENT_SCORE
                    else "SCORED_BELOW_75"
                )
            except Exception as exc:  # noqa: BLE001
                row["Scoring Status"] = (
                    f"SCORING_ERROR:{type(exc).__name__}"
                )
        rows.append(row)

    result = pd.DataFrame(rows)
    if result.empty:
        return result

    result["BNM_Combined_Score"] = np.nan
    result["BNM_Shadow_Rank"] = pd.Series(
        [pd.NA] * len(result), dtype="Int64"
    )
    result["BNM_Shadow_Selected"] = False
    rankable = result[
        result["BNM_Eligible"]
        & result["Investment Score Pass"]
        & pd.to_numeric(result["volatility"], errors="coerce").gt(0)
        & pd.to_numeric(result["momentum"], errors="coerce").notna()
    ].copy()

    if not rankable.empty:
        rankable["Momentum Rank"] = rankable.groupby(
            "decision_date"
        )["momentum"].rank(pct=True)
        rankable["Momentum/Volatility"] = (
            rankable["momentum"] / rankable["volatility"]
        )
        rankable["Momentum/Volatility Rank"] = rankable.groupby(
            "decision_date"
        )["Momentum/Volatility"].rank(pct=True)
        rankable["BNM_Combined_Score"] = (
            rankable["Momentum Rank"]
            + rankable["Momentum/Volatility Rank"]
        ) / 2
        rankable = rankable.sort_values(
            ["decision_date", "BNM_Combined_Score", "Ticker"],
            ascending=[True, False, True],
        )
        rankable["BNM_Shadow_Rank"] = (
            rankable.groupby("decision_date").cumcount() + 1
        )
        # Selection is assigned after production decisions are available,
        # using the production BUY NEW count as the daily comparison target.
        rankable["BNM_Shadow_Selected"] = False
        result = result.drop(
            columns=["BNM_Combined_Score", "BNM_Shadow_Rank",
                     "BNM_Shadow_Selected"]
        ).merge(
            rankable[["Ticker", "decision_date", "BNM_Combined_Score",
                      "BNM_Shadow_Rank", "BNM_Shadow_Selected"]],
            on=["Ticker", "decision_date"], how="left",
            validate="one_to_one",
        )
        result["BNM_Shadow_Selected"] = (
            result["BNM_Shadow_Selected"].fillna(False).astype(bool)
        )
    return result


def save_buy_new_momentum_shadow(shadow, production_decisions):
    """Write shadow evidence separately and annotate production BUY NEW actions."""
    output = shadow.copy() if isinstance(shadow, pd.DataFrame) else pd.DataFrame()
    production = pd.DataFrame(columns=["Ticker", "Production Action"])
    if (
        isinstance(production_decisions, pd.DataFrame)
        and not production_decisions.empty
        and {"Ticker", "Action"}.issubset(production_decisions.columns)
    ):
        production = production_decisions[["Ticker", "Action"]].copy()
        production["Ticker"] = (
            production["Ticker"].astype(str).str.upper().str.strip()
        )
        production = production.drop_duplicates("Ticker").rename(
            columns={"Action": "Production Action"}
            )
    if not output.empty:
        output = output.merge(production, on="Ticker", how="left")
        output["Production BUY NEW"] = (
            output["Production Action"].astype(str).str.upper().eq("BUY NEW")
        )
        output["BNM_Shadow_Selected"] = False
        production_buy_new_count = (
            int(
                production["Production Action"].astype(str).str.upper()
                .eq("BUY NEW").sum()
            )
            if not production.empty else 0
        )
        output["BNM_Selection_Target"] = production_buy_new_count

        # Compare like-for-like: select the same number of candidates as
        # production BUY NEW, from the latest available signal date only.
        if (
            production_buy_new_count > 0
            and {"decision_date", "BNM_Shadow_Rank"}.issubset(output.columns)
        ):
            latest_date = output["decision_date"].dropna().max()
            latest = output[
                output["decision_date"].eq(latest_date)
                & output["BNM_Shadow_Rank"].notna()
            ].sort_values("BNM_Shadow_Rank")
            selected_index = latest.head(production_buy_new_count).index
            output.loc[selected_index, "BNM_Shadow_Selected"] = True
    directory = Path("reports") / "buy_new_momentum_shadow"
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S_UTC")
    path = directory / f"buy_new_momentum_shadow_{stamp}.csv"
    output.to_csv(path, index=False)
    print(
        "BUY NEW SHADOW:",
        f"candidates={len(output)}",
        f"eligible={int(output['BNM_Eligible'].sum()) if 'BNM_Eligible' in output else 0}",
        f"score_pass={int(output['Investment Score Pass'].sum()) if 'Investment Score Pass' in output else 0}",
        f"ranked={int(output['BNM_Shadow_Selected'].sum()) if 'BNM_Shadow_Selected' in output else 0}",
        f"production_buy_new={int(output['Production BUY NEW'].sum()) if 'Production BUY NEW' in output else 0}",
        f"report={path}",
    )
    return path
