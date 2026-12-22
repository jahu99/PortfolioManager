"""Research-only early momentum alternatives; no production dependencies beyond indicators."""
from __future__ import annotations

import numpy as np
import pandas as pd

from analysis.indicators import add_indicators


PIPELINES = ("MOMENTUM_ACCELERATION", "TREND_INITIATION", "HYBRID")


def _features(raw: pd.DataFrame) -> pd.DataFrame:
    frame = raw.copy()
    frame.index = pd.to_datetime(frame.index)
    if frame.index.tz is not None:
        frame.index = frame.index.tz_localize(None)
    frame = frame[~frame.index.duplicated(keep="last")].sort_index()
    required = {"Open", "High", "Low", "Close", "Volume"}
    if not required.issubset(frame.columns):
        return pd.DataFrame()
    frame = add_indicators(frame)
    if frame.empty:
        return frame
    close = pd.to_numeric(frame["Close"], errors="coerce")
    volume = pd.to_numeric(frame["Volume"], errors="coerce")
    frame["RET5"] = close.pct_change(5) * 100
    frame["RET20"] = close.pct_change(20) * 100
    frame["RET60"] = close.pct_change(60) * 100
    frame["ACCEL5"] = frame["RET5"] - frame["RET5"].shift(5)
    frame["ACCEL20"] = frame["RET20"] - frame["RET20"].shift(10)
    frame["VOL_RATIO"] = volume / volume.rolling(20).mean()
    frame["EXT50"] = (close / frame["SMA50"] - 1) * 100
    frame["SMA50_SLOPE"] = (frame["SMA50"] / frame["SMA50"].shift(10) - 1) * 100
    frame["HIGH20_PRIOR"] = frame["High"].shift(1).rolling(20).max()
    frame["HIGH40_PRIOR"] = frame["High"].shift(1).rolling(40).max()
    frame["BREAK20"] = (close / frame["HIGH20_PRIOR"] - 1) * 100
    frame["BREAK40"] = (close / frame["HIGH40_PRIOR"] - 1) * 100
    return frame.replace([np.inf, -np.inf], np.nan)


def _normalise(series: pd.Series) -> pd.Series:
    s = pd.to_numeric(series, errors="coerce")
    lo, hi = s.quantile(0.05), s.quantile(0.95)
    if pd.isna(lo) or pd.isna(hi) or hi <= lo:
        return pd.Series(0.5, index=s.index)
    return ((s.clip(lo, hi) - lo) / (hi - lo)).fillna(0.0)


def build_raw_pipeline_candidates(
    histories: dict[str, pd.DataFrame],
    start_date: str | None = None,
    end_date: str | None = None,
) -> pd.DataFrame:
    """Build point-in-time candidate rows for three independent daily rankers."""
    pieces = []
    for ticker, raw in histories.items():
        try:
            frame = _features(raw)
            if frame.empty or len(frame) < 220:
                continue
            close = frame["Close"]
            trend = (close > frame["SMA200"]) & (frame["SMA50"] > frame["SMA200"])
            slope = frame["SMA50_SLOPE"] > 0
            liquid = frame["Volume"].rolling(20).mean() > 0
            not_extended = frame["EXT50"].between(-5, 15)
            healthy_rsi = frame["RSI"].between(40, 80)

            # A: acceleration before requiring a mature, high absolute momentum score.
            accel = (
                trend & slope & liquid & healthy_rsi & not_extended
                & (frame["ACCEL5"] >= 0.0)
                & (frame["RET5"].between(-3, 10))
                & (frame["RET20"] <= 20)
                & (frame["VOL_RATIO"] >= 0.85)
            )

            # B: first close through a prior range high, with volume and trend confirmation.
            breakout = (
                trend & slope & liquid & healthy_rsi & not_extended
                & (close > frame["HIGH20_PRIOR"])
                & (frame["VOL_RATIO"] >= 1.0)
                & (frame["RET5"].between(-3, 12))
                & (frame["RET20"] <= 25)
            )

            # Hybrid deliberately takes the union, then ranks a cross-sectional blend.
            mask = (accel | breakout)
            if start_date:
                mask &= frame.index >= pd.Timestamp(start_date)
            if end_date:
                mask &= frame.index <= pd.Timestamp(end_date)
            selected = frame.loc[mask].copy()
            if selected.empty:
                continue
            selected["Ticker"] = str(ticker).upper().strip()
            selected["Signal Date"] = selected.index.strftime("%Y-%m-%d")
            selected["Acceleration Score"] = (
                0.55 * _normalise(selected["ACCEL5"])
                + 0.25 * _normalise(selected["RET5"])
                + 0.20 * _normalise(selected["VOL_RATIO"])
            )
            selected["Breakout Score"] = (
                0.50 * _normalise(selected["BREAK20"])
                + 0.30 * _normalise(selected["VOL_RATIO"])
                + 0.20 * _normalise(selected["SMA50_SLOPE"])
            )
            selected["Extension Penalty"] = selected["EXT50"].clip(lower=0) / 10
            selected["Hybrid Score"] = (
                0.45 * selected["Acceleration Score"]
                + 0.40 * selected["Breakout Score"]
                + 0.15 * (1 - selected["Extension Penalty"].clip(0, 1))
            )
            selected["Acceleration Eligible"] = accel.loc[selected.index].astype(bool)
            selected["Breakout Eligible"] = breakout.loc[selected.index].astype(bool)
            pieces.append(selected.reset_index(drop=True))
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
    return pd.concat(pieces, ignore_index=True) if pieces else pd.DataFrame()


def rank_pipeline_candidates(raw: pd.DataFrame, slots: int = 3) -> dict[str, pd.DataFrame]:
    """Select up to slots per date for each pipeline; allow repeat dates, no look-ahead."""
    if raw.empty:
        return {name: pd.DataFrame() for name in PIPELINES}
    rules = {
        "MOMENTUM_ACCELERATION": (
            raw[raw["Acceleration Eligible"]],
            ["Acceleration Score", "ACCEL5", "VOL_RATIO", "Ticker"],
            [False, False, False, True],
        ),
        "TREND_INITIATION": (
            raw[raw["Breakout Eligible"]],
            ["Breakout Score", "BREAK20", "VOL_RATIO", "Ticker"],
            [False, False, False, True],
        ),
        "HYBRID": (
            raw,
            ["Hybrid Score", "Acceleration Score", "Breakout Score", "Ticker"],
            [False, False, False, True],
        ),
    }
    output = {}
    for name, (frame, columns, ascending) in rules.items():
        if frame.empty:
            output[name] = pd.DataFrame()
            continue
        # Cross-sectional percentiles are calculated within each signal date;
        # per-ticker time-series scaling would make scores incomparable.
        frame = frame.copy()
        for source, target in (
            ("ACCEL5", "_ACCEL_PCT"), ("RET5", "_RET5_PCT"),
            ("VOL_RATIO", "_VOLUME_PCT"), ("BREAK20", "_BREAKOUT_PCT"),
            ("SMA50_SLOPE", "_SLOPE_PCT"),
        ):
            frame[target] = frame.groupby("Signal Date")[source].rank(pct=True)
        frame["Acceleration Score"] = (
            0.55 * frame["_ACCEL_PCT"] + 0.25 * frame["_RET5_PCT"]
            + 0.20 * frame["_VOLUME_PCT"]
        )
        frame["Breakout Score"] = (
            0.50 * frame["_BREAKOUT_PCT"] + 0.30 * frame["_VOLUME_PCT"]
            + 0.20 * frame["_SLOPE_PCT"]
        )
        frame["Hybrid Score"] = (
            0.45 * frame["Acceleration Score"]
            + 0.40 * frame["Breakout Score"]
            + 0.15 * (1 - frame["Extension Penalty"].clip(0, 1))
        )
        # First qualifying trigger per ticker/pipeline prevents repeated re-entry.
        frame = frame.sort_values(["Signal Date", "Ticker"], kind="mergesort")
        frame = frame.drop_duplicates("Ticker", keep="first")
        ranked = frame.sort_values(
            ["Signal Date", *columns],
            ascending=[True, *ascending],
            kind="mergesort",
        ).copy()
        ranked["Daily Rank"] = ranked.groupby("Signal Date").cumcount() + 1
        ranked = ranked[ranked["Daily Rank"] <= int(slots)].copy()
        ranked["Pipeline"] = name
        output[name] = ranked
    return output
