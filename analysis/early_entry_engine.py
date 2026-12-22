"""Point-in-time early-entry signal engine for historical BUY NEW comparison.

This is a research-only alternative. It does not modify production scoring or
BUY NEW eligibility. All features are calculated from rows available on or
before each signal date.
"""
from __future__ import annotations

import pandas as pd

from analysis.indicators import add_indicators


def _technical_score_series(frame: pd.DataFrame) -> pd.Series:
    """Vectorised reproduction of analysis.scorer.score_stock()."""
    close = pd.to_numeric(frame["Close"], errors="coerce")
    sma50 = pd.to_numeric(frame["SMA50"], errors="coerce")
    sma200 = pd.to_numeric(frame["SMA200"], errors="coerce")
    rsi = pd.to_numeric(frame["RSI"], errors="coerce")
    ret3m = pd.to_numeric(frame["Return_3m"], errors="coerce")
    volume = pd.to_numeric(frame["Volume"], errors="coerce")
    volume_avg = pd.to_numeric(frame["Volume_avg"], errors="coerce")

    trend = (close > sma200).astype(int) * 25
    trend += (close > sma50).astype(int) * 15

    momentum = rsi.between(50, 70).astype(int) * 15
    momentum += (ret3m > 0.20).astype(int) * 15
    momentum += ((ret3m > 0) & (ret3m <= 0.20)).astype(int) * 8

    ratio = volume.div(volume_avg.where(volume_avg > 0))
    volume_score = (ratio > 1.5).astype(int) * 20
    volume_score += ((ratio > 1.2) & (ratio <= 1.5)).astype(int) * 10

    risk = (close > sma200).astype(int) * 8 + 2
    return (trend + momentum + volume_score + risk).clip(upper=100)


def build_early_entry_signals(
    ticker: str,
    raw_prices: pd.DataFrame,
    start_date: str | None = None,
    end_date: str | None = None,
) -> pd.DataFrame:
    """Return first qualifying signal per ticker using the frozen research rule."""
    if raw_prices is None or raw_prices.empty:
        return pd.DataFrame()

    frame = raw_prices.copy()
    frame.index = pd.to_datetime(frame.index).tz_localize(None)
    frame = frame[~frame.index.duplicated(keep="last")].sort_index()

    required = {"Open", "High", "Low", "Close", "Volume"}
    if not required.issubset(frame.columns):
        return pd.DataFrame()

    frame = add_indicators(frame)
    if frame.empty or len(frame) < 210:
        return pd.DataFrame()

    close = pd.to_numeric(frame["Close"], errors="coerce")
    volume = pd.to_numeric(frame["Volume"], errors="coerce")
    frame["Technical Score"] = _technical_score_series(frame)
    frame["Score Improvement 5D"] = (
        frame["Technical Score"] - frame["Technical Score"].shift(5)
    )
    frame["Return 5D %"] = close.pct_change(5) * 100
    frame["Return 20D %"] = close.pct_change(20) * 100
    frame["SMA50 Slope 10D %"] = (
        frame["SMA50"] / frame["SMA50"].shift(10) - 1
    ) * 100
    frame["Volume Participation"] = (
        volume.rolling(5).mean() / volume.rolling(20).mean()
    )
    frame["Extension SMA50 %"] = (
        close / frame["SMA50"] - 1
    ) * 100

    # Frozen development rule. No future observations enter these features.
    eligible = (
        frame["Technical Score"].between(60, 74, inclusive="both")
        & (frame["Score Improvement 5D"] >= 8)
        & (close > frame["SMA200"])
        & (close > frame["SMA50"])
        & (frame["SMA50 Slope 10D %"] > 0)
        & frame["RSI"].between(40, 75, inclusive="both")
        & frame["Return 5D %"].between(0, 8, inclusive="both")
        & (frame["Return 20D %"] <= 12)
        & (frame["Extension SMA50 %"] <= 8)
        & (frame["Volume Participation"] >= 1.05)
    ).fillna(False)

    dates = pd.to_datetime(frame.index)
    if start_date:
        eligible &= dates >= pd.Timestamp(start_date)
    if end_date:
        eligible &= dates <= pd.Timestamp(end_date)

    hits = frame.loc[eligible].copy()
    if hits.empty:
        return pd.DataFrame()

    # First qualifying event only: no repeated daily re-entry in this test.
    hits = hits.iloc[[0]].copy()
    hits.insert(0, "Ticker", str(ticker).upper().strip())
    hits["Signal Date"] = pd.to_datetime(hits.index).date.astype(str)
    return hits.reset_index(drop=True)


def rank_daily_signals(signals: pd.DataFrame, slots: int = 3) -> pd.DataFrame:
    """Select a maximum of three candidates per signal date."""
    if signals is None or signals.empty:
        return pd.DataFrame()

    ranked = signals.copy()
    ranked = ranked.sort_values(
        ["Signal Date", "Score Improvement 5D", "Volume Participation",
         "Return 5D %", "Ticker"],
        ascending=[True, False, False, True, True],
        kind="mergesort",
    )
    ranked["Daily Rank"] = ranked.groupby("Signal Date").cumcount() + 1
    ranked["Selected"] = ranked["Daily Rank"] <= int(slots)
    return ranked.loc[ranked["Selected"]].copy()
