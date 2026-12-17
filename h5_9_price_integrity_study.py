#!/usr/bin/env python3
"""
H5.9 point-in-time price-integrity study.

Read-only with respect to source reports and Yahoo price caches.
Writes a new audit directory under ~/Downloads/h5_integrity_h59.

Optional Yahoo corporate-action lookups are read-only network requests.
They are corroborating evidence only; absence of a returned action does not
prove that a price discontinuity is erroneous.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path.home()
DOWNLOADS = ROOT / "Downloads"
CANDIDATES_FILE = DOWNLOADS / "h5_historical_candidates.csv"
PORTFOLIOS_FILE = DOWNLOADS / "h5_historical_portfolios.csv"
CACHE_DIR = ROOT / "Documents" / "stock-momentum-agent" / "cache" / "prices"
OUT_DIR = DOWNLOADS / "h5_integrity_h59"

JUMP_THRESHOLD = 15.0
RATIO_THRESHOLD = 1.0
HORIZONS = (5, 20)


def norm(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value).lower())


def find_col(df: pd.DataFrame, aliases: list[str], required: bool = True) -> str | None:
    by_norm = {norm(c): c for c in df.columns}
    for alias in aliases:
        if norm(alias) in by_norm:
            return by_norm[norm(alias)]
    if required:
        raise ValueError(
            f"Could not find any of {aliases}. Available columns: {list(df.columns)}"
        )
    return None


def parse_dates(series: pd.Series) -> pd.Series:
    """Parse integer YYYYMMDD exports and ordinary date/timestamp values."""
    parsed = []

    for value in series.tolist():
        if pd.isna(value):
            parsed.append(pd.NaT)
            continue

        text = str(value).strip()

        if len(text) == 8 and text.isdigit():
            parsed.append(
                pd.to_datetime(text, format="%Y%m%d", errors="coerce")
            )
        else:
            parsed.append(
                pd.to_datetime(text, errors="coerce")
            )

    result = pd.Series(
        pd.to_datetime(parsed, errors="coerce"),
        index=series.index,
    )

    return result.dt.normalize()


def clean_ticker(value: object) -> str:
    if pd.isna(value):
        return ""
    return str(value).strip().upper()


def load_cache(path: Path) -> pd.DataFrame | None:
    try:
        df = pd.read_parquet(path)
    except Exception as exc:
        print(f"WARNING: cannot read {path.name}: {exc}")
        return None

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [
            " ".join(str(x) for x in col if str(x) not in ("", "None"))
            for col in df.columns
        ]

    date_col = find_col(df, ["Date", "Datetime", "Timestamp"], required=False)
    if date_col:
        dates = pd.to_datetime(df[date_col], errors="coerce")
        df = df.drop(columns=[date_col])
    else:
        dates = pd.to_datetime(df.index, errors="coerce")

    df.index = pd.DatetimeIndex(dates).tz_localize(None).normalize()
    df = df.loc[~df.index.isna()].sort_index()
    df = df[~df.index.duplicated(keep="last")]

    rename = {}
    for canonical, aliases in {
        "Open": ["Open"],
        "High": ["High"],
        "Low": ["Low"],
        "Close": ["Close"],
        "Adj Close": ["Adj Close", "AdjClose", "Adjusted Close"],
        "Volume": ["Volume"],
    }.items():
        col = find_col(df, aliases, required=False)
        if col:
            rename[col] = canonical
    df = df.rename(columns=rename)
    for col in ["Open", "High", "Low", "Close", "Adj Close", "Volume"]:
        if col not in df:
            df[col] = np.nan
        df[col] = pd.to_numeric(df[col], errors="coerce")

    if df["Close"].notna().sum() < 2:
        return None
    if df["Adj Close"].isna().all():
        df["Adj Close"] = df["Close"]
    df["adjustment_factor"] = df["Adj Close"] / df["Close"]
    df["close_return_pct"] = df["Close"].pct_change() * 100.0
    df["adj_close_return_pct"] = df["Adj Close"].pct_change() * 100.0
    df["ratio_change_pct"] = df["adjustment_factor"].pct_change() * 100.0
    return df


def load_candidates() -> pd.DataFrame:
    if not CANDIDATES_FILE.exists():
        raise FileNotFoundError(CANDIDATES_FILE)
    if not PORTFOLIOS_FILE.exists():
        raise FileNotFoundError(PORTFOLIOS_FILE)

    c = pd.read_csv(CANDIDATES_FILE, low_memory=False)
    p = pd.read_csv(PORTFOLIOS_FILE, low_memory=False)

    aliases = {
        "report_date": ["report_date", "Date", "Report Date"],
        "report_time": ["report_time", "Report Time"],
        "report_run_id": ["report_run_id", "Report Run ID"],
        "ticker": ["Ticker", "Symbol"],
        "signal": ["Signal", "Recommendation"],
        "score": ["Investment Score", "Investment_Score", "InvestmentScore"],
        "price": ["Price", "Report Price", "Current Price"],
        "sma50": ["SMA50", "SMA 50"],
        "sma200": ["SMA200", "SMA 200"],
    }
    cols = {k: find_col(c, v, required=(k not in ("price", "sma50", "sma200")))
            for k, v in aliases.items()}
    c = c.rename(columns={v: k for k, v in cols.items() if v})
    c["report_date"] = parse_dates(c["report_date"])
    c["ticker"] = c["ticker"].map(clean_ticker)
    c["score"] = pd.to_numeric(c["score"], errors="coerce")
    c["signal"] = c["signal"].astype(str).str.strip().str.upper()
    c["report_time_sort"] = (
        c["report_time"].astype(str).str.replace(r"\D", "", regex=True).str.zfill(6)
        if "report_time" in c else "000000"
    )
    c = c.dropna(subset=["report_date"])
    c = c[(c["ticker"] != "") & c["score"].notna()]

    # Latest report run per report date, paired with that run's own holdings.
    run_times = (
        c[["report_date", "report_run_id", "report_time_sort"]]
        .drop_duplicates()
        .sort_values(["report_date", "report_time_sort", "report_run_id"])
    )
    latest = run_times.groupby("report_date", as_index=False).tail(1)
    c = c.merge(latest[["report_date", "report_run_id"]], on=["report_date", "report_run_id"])

    p_ticker = find_col(p, ["Ticker", "Symbol"])
    p_run = find_col(p, ["report_run_id", "Report Run ID"])
    p_type = find_col(p, ["Type", "Asset Type"], required=False)
    p_sheet = find_col(p, ["source_sheet", "Source Sheet"], required=False)
    p = p.copy()
    p["_ticker"] = p[p_ticker].map(clean_ticker)
    p["_run"] = p[p_run].astype(str)
    if p_type:
        p = p[p[p_type].astype(str).str.strip().str.upper().eq("STOCK")]
    if p_sheet:
        p = p[p[p_sheet].astype(str).str.strip().str.upper().eq("PORTFOLIO")]
    held = set(zip(p["_run"], p["_ticker"]))

    c = c[
        ~c.apply(lambda r: (str(r["report_run_id"]), r["ticker"]) in held, axis=1)
    ].copy()
    c = c[
        (c["score"] >= 75)
        & c["signal"].isin(["BUY", "STRONG BUY"])
    ].copy()

    c = c.sort_values(
        ["report_date", "ticker", "score"],
        ascending=[True, True, False],
    ).drop_duplicates(["report_run_id", "ticker"], keep="first")

    keep = [
        "report_run_id", "report_date", "report_time_sort", "ticker",
        "signal", "score",
    ]
    for col in ["price", "sma50", "sma200"]:
        if col in c:
            c[col] = pd.to_numeric(c[col], errors="coerce")
            keep.append(col)
    return c[keep].reset_index(drop=True)


def build_events(cache_by_ticker: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = []
    for ticker, df in cache_by_ticker.items():
        prev_close = df["Close"].shift(1)
        prev_adj = df["Adj Close"].shift(1)
        for date, row in df.iterrows():
            cr = row["close_return_pct"]
            ar = row["adj_close_return_pct"]
            rr = row["ratio_change_pct"]
            close_flag = pd.notna(cr) and abs(cr) >= JUMP_THRESHOLD
            adj_flag = pd.notna(ar) and abs(ar) >= JUMP_THRESHOLD
            ratio_flag = pd.notna(rr) and abs(rr) >= RATIO_THRESHOLD
            if close_flag or adj_flag or ratio_flag:
                rows.append({
                    "ticker": ticker,
                    "event_date": date,
                    "previous_date": df.index[df.index.get_loc(date) - 1]
                        if df.index.get_loc(date) > 0 else pd.NaT,
                    "previous_close": prev_close.loc[date],
                    "close": row["Close"],
                    "close_return_pct": cr,
                    "previous_adj_close": prev_adj.loc[date],
                    "adj_close": row["Adj Close"],
                    "adj_close_return_pct": ar,
                    "adjustment_factor": row["adjustment_factor"],
                    "ratio_change_pct": rr,
                    "open": row["Open"],
                    "high": row["High"],
                    "low": row["Low"],
                    "volume": row["Volume"],
                    "close_jump_flag": bool(close_flag),
                    "adj_close_jump_flag": bool(adj_flag),
                    "ratio_change_flag": bool(ratio_flag),
                })
    return pd.DataFrame(rows)


def attach_action_evidence(events: pd.DataFrame, enabled: bool) -> pd.DataFrame:
    events = events.copy()
    events["action_lookup_status"] = "not_requested"
    events["matched_action_date"] = pd.NaT
    events["matched_action_type"] = ""
    events["matched_action_value"] = np.nan
    if not enabled or events.empty:
        return events

    try:
        import yfinance as yf
    except Exception:
        events["action_lookup_status"] = "yfinance_unavailable"
        return events

    flagged_tickers = sorted(events["ticker"].dropna().unique())
    print(f"\nChecking Yahoo corporate-action records for {len(flagged_tickers)} flagged tickers...")
    action_rows = []
    for i, ticker in enumerate(flagged_tickers, 1):
        try:
            actions = yf.Ticker(ticker).actions
            if actions is None or actions.empty:
                action_rows.append({"ticker": ticker, "status": "no_actions_returned"})
            else:
                actions = actions.copy()
                actions.index = pd.to_datetime(actions.index, errors="coerce").tz_localize(None).normalize()
                for dt, r in actions.iterrows():
                    for col in actions.columns:
                        value = pd.to_numeric(pd.Series([r[col]]), errors="coerce").iloc[0]
                        if pd.notna(value) and value != 0:
                            action_rows.append({
                                "ticker": ticker, "action_date": dt,
                                "action_type": str(col), "action_value": float(value),
                                "status": "action_returned",
                            })
                if not any(x.get("ticker") == ticker for x in action_rows):
                    action_rows.append({"ticker": ticker, "status": "no_nonzero_actions"})
        except Exception as exc:
            action_rows.append({"ticker": ticker, "status": f"lookup_error: {type(exc).__name__}"})
        if i % 25 == 0:
            print(f"  {i}/{len(flagged_tickers)} tickers checked")
        time.sleep(0.12)

    actions_df = pd.DataFrame(action_rows)
    actions_df.to_csv(OUT_DIR / "yahoo_corporate_actions.csv", index=False)
    if actions_df.empty or "action_date" not in actions_df:
        events["action_lookup_status"] = "no_action_dates_returned"
        return events

    action_dates = actions_df.dropna(subset=["action_date"]).copy()
    action_dates["action_date"] = pd.to_datetime(action_dates["action_date"]).dt.normalize()
    for idx, event in events.iterrows():
        matches = action_dates[
            (action_dates["ticker"] == event["ticker"])
            & ((action_dates["action_date"] - event["event_date"]).abs().dt.days <= 3)
        ].copy()
        if not matches.empty:
            matches["distance"] = (matches["action_date"] - event["event_date"]).abs().dt.days
            match = matches.sort_values(["distance", "action_date"]).iloc[0]
            events.at[idx, "action_lookup_status"] = "action_within_3_calendar_days"
            events.at[idx, "matched_action_date"] = match["action_date"]
            events.at[idx, "matched_action_type"] = match["action_type"]
            events.at[idx, "matched_action_value"] = match["action_value"]
        else:
            status = actions_df.loc[actions_df["ticker"] == event["ticker"], "status"]
            events.at[idx, "action_lookup_status"] = (
                status.iloc[0] if not status.empty else "no_action_match"
            )
    return events


def build_observations(candidates: pd.DataFrame, cache_by_ticker: dict[str, pd.DataFrame],
                       events: pd.DataFrame) -> pd.DataFrame:
    event_dates = {
        t: sorted(pd.to_datetime(g["event_date"]).tolist())
        for t, g in events.groupby("ticker")
    } if not events.empty else {}

    rows = []
    for _, rec in candidates.iterrows():
        ticker = rec["ticker"]
        df = cache_by_ticker.get(ticker)
        base = rec.to_dict()
        if df is None:
            rows.append({**base, "cache_status": "missing"})
            continue

        dates = df.index
        report_date = pd.Timestamp(rec["report_date"])
        same_pos = int(dates.searchsorted(report_date, side="left"))
        next_pos = int(dates.searchsorted(report_date, side="right"))

        for convention, entry_pos in [
            ("same_session_open", same_pos),
            ("next_session_open", next_pos),
        ]:
            item = {**base, "entry_convention": convention}
            if entry_pos >= len(df):
                rows.append({**item, "cache_status": "no_entry_bar"})
                continue

            entry_date = dates[entry_pos]
            entry = df.iloc[entry_pos]
            factor_entry = entry["adjustment_factor"]
            raw_open = entry["Open"]
            adj_open = raw_open * factor_entry if pd.notna(raw_open) and pd.notna(factor_entry) else np.nan

            # Flag events in the preceding 20/50/200 sessions, on entry,
            # inside each outcome window, or after the longest outcome window.
            ticker_events = event_dates.get(ticker, [])
            entry_loc = entry_pos
            ev_positions = []
            for ev_date in ticker_events:
                ev_pos = int(dates.searchsorted(ev_date))
                if ev_pos < len(dates) and dates[ev_pos] == ev_date:
                    ev_positions.append((ev_date, ev_pos))

            pre_flags = {}
            for lookback in (20, 50, 200):
                pre_flags[f"event_in_prior_{lookback}s"] = any(
                    entry_loc - lookback <= ep < entry_loc for _, ep in ev_positions
                )

            for horizon in HORIZONS:
                exit_pos = entry_pos + horizon - 1
                if exit_pos >= len(df):
                    item[f"forward_{horizon}d_status"] = "insufficient_future_bars"
                    continue
                exit_row = df.iloc[exit_pos]
                raw_exit = exit_row["Close"]
                adj_exit = exit_row["Adj Close"]
                factor_exit = exit_row["adjustment_factor"]
                adj_close = raw_exit * factor_exit if pd.notna(raw_exit) and pd.notna(factor_exit) else np.nan

                raw_ret = (raw_exit / raw_open - 1) * 100 if pd.notna(raw_open) and raw_open else np.nan
                adj_ret = (adj_close / adj_open - 1) * 100 if pd.notna(adj_open) and adj_open else np.nan
                close_only_adj_ret = (adj_exit / (raw_open * factor_entry) - 1) * 100 if pd.notna(adj_exit) and pd.notna(adj_open) and adj_open else np.nan

                window_events = [
                    (d, ep) for d, ep in ev_positions
                    if entry_pos <= ep <= exit_pos
                ]
                item[f"forward_{horizon}d_raw_open_to_close_pct"] = raw_ret
                item[f"forward_{horizon}d_adjusted_open_to_adjusted_close_pct"] = adj_ret
                item[f"forward_{horizon}d_adjclose_over_adjusted_open_pct"] = close_only_adj_ret
                item[f"forward_{horizon}d_entry_date"] = entry_date
                item[f"forward_{horizon}d_exit_date"] = dates[exit_pos]
                item[f"forward_{horizon}d_event_in_window"] = bool(window_events)
                item[f"forward_{horizon}d_event_count_in_window"] = len(window_events)
                item[f"forward_{horizon}d_event_dates"] = ";".join(
                    d.strftime("%Y-%m-%d") for d, _ in window_events
                )
                item[f"forward_{horizon}d_status"] = "ok"

            item.update(pre_flags)
            item["entry_date"] = entry_date
            item["entry_open"] = raw_open
            item["entry_adjusted_open"] = adj_open
            item["entry_adjustment_factor"] = factor_entry
            item["cache_status"] = "ok"
            rows.append(item)

    out = pd.DataFrame(rows)
    return out



def build_sma_validation(candidates: pd.DataFrame,
                         cache_by_ticker: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = []
    for _, rec in candidates.iterrows():
        ticker = rec["ticker"]
        df = cache_by_ticker.get(ticker)
        row = {
            "report_run_id": rec["report_run_id"],
            "report_date": rec["report_date"],
            "ticker": ticker,
            "signal": rec["signal"],
            "investment_score": rec["score"],
            "report_price": rec.get("price", np.nan),
            "report_sma50": rec.get("sma50", np.nan),
            "report_sma200": rec.get("sma200", np.nan),
        }
        if df is None:
            row["cache_status"] = "missing"
            rows.append(row)
            continue
        prior = df.loc[df.index < pd.Timestamp(rec["report_date"])]
        row["prior_sessions_available"] = len(prior)
        row["cache_status"] = "ok"
        for n in (20, 50, 200):
            if len(prior) >= n:
                tail = prior.tail(n)
                raw_mean = tail["Close"].mean()
                adj_mean = tail["Adj Close"].mean()
                row[f"prior_{n}s_close_sma"] = raw_mean
                row[f"prior_{n}s_adjclose_sma"] = adj_mean
            else:
                row[f"prior_{n}s_close_sma"] = np.nan
                row[f"prior_{n}s_adjclose_sma"] = np.nan

        for n, report_col in ((50, "sma50"), (200, "sma200")):
            reported = rec.get(report_col, np.nan)
            computed = row.get(f"prior_{n}s_close_sma", np.nan)
            if pd.notna(reported) and pd.notna(computed) and computed != 0:
                row[f"sma{n}_raw_abs_difference_pct"] = abs(reported / computed - 1) * 100
                row[f"sma{n}_raw_signed_difference_pct"] = (reported / computed - 1) * 100
            else:
                row[f"sma{n}_raw_abs_difference_pct"] = np.nan
                row[f"sma{n}_raw_signed_difference_pct"] = np.nan
        rows.append(row)
    return pd.DataFrame(rows)


def make_sensitivity(obs: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for convention, group in obs.groupby("entry_convention"):
        for horizon in HORIZONS:
            raw_col = f"forward_{horizon}d_raw_open_to_close_pct"
            adj_col = f"forward_{horizon}d_adjusted_open_to_adjusted_close_pct"
            window_col = f"forward_{horizon}d_event_in_window"
            status_col = f"forward_{horizon}d_status"
            for treatment, mask in [
                ("all_available", group[status_col].eq("ok")),
                ("exclude_prior_20s_events", group[status_col].eq("ok") & ~group.get("event_in_prior_20s", pd.Series(False, index=group.index)).fillna(False)),
                ("exclude_prior_50s_events", group[status_col].eq("ok") & ~group.get("event_in_prior_50s", pd.Series(False, index=group.index)).fillna(False)),
                ("exclude_prior_200s_events", group[status_col].eq("ok") & ~group.get("event_in_prior_200s", pd.Series(False, index=group.index)).fillna(False)),
                ("exclude_events_during_horizon", group[status_col].eq("ok") & ~group[window_col].fillna(False)),
                ("exclude_prior_200s_and_horizon_events",
                 group[status_col].eq("ok")
                 & ~group.get("event_in_prior_200s", False).fillna(False)
                 & ~group[window_col].fillna(False)),
            ]:
                sub = group.loc[mask]
                for basis, col in [("raw", raw_col), ("adjusted", adj_col)]:
                    values = pd.to_numeric(sub[col], errors="coerce").dropna()
                    rows.append({
                        "entry_convention": convention,
                        "horizon_sessions": horizon,
                        "treatment": treatment,
                        "return_basis": basis,
                        "n": len(values),
                        "mean_pct": values.mean() if len(values) else np.nan,
                        "median_pct": values.median() if len(values) else np.nan,
                        "positive_pct": (values > 0).mean() * 100 if len(values) else np.nan,
                        "p10_pct": values.quantile(.10) if len(values) else np.nan,
                        "p90_pct": values.quantile(.90) if len(values) else np.nan,
                    })
    return pd.DataFrame(rows)


def make_event_filter_diagnostic(obs: pd.DataFrame) -> pd.DataFrame:
    """Show whether each event exclusion actually removes valid outcomes."""
    rows = []
    for convention, group in obs.groupby("entry_convention"):
        for horizon in HORIZONS:
            status_col = f"forward_{horizon}d_status"
            window_col = f"forward_{horizon}d_event_in_window"
            raw_col = f"forward_{horizon}d_raw_open_to_close_pct"
            adj_col = f"forward_{horizon}d_adjusted_open_to_adjusted_close_pct"

            status_ok = group[status_col].eq("ok")
            prior_flags = {}
            for lookback in (20, 50, 200):
                col = f"event_in_prior_{lookback}s"
                prior_flags[lookback] = (
                    group[col].fillna(False).astype(bool)
                    if col in group else pd.Series(False, index=group.index)
                )
            window_flags = (
                group[window_col].fillna(False).astype(bool)
                if window_col in group else pd.Series(False, index=group.index)
            )

            treatments = [
                ("all_available", status_ok),
                ("exclude_prior_20s_events", status_ok & ~prior_flags[20]),
                ("exclude_prior_50s_events", status_ok & ~prior_flags[50]),
                ("exclude_prior_200s_events", status_ok & ~prior_flags[200]),
                ("exclude_events_during_horizon", status_ok & ~window_flags),
                ("exclude_prior_200s_and_horizon_events",
                 status_ok & ~prior_flags[200] & ~window_flags),
            ]

            for treatment, mask in treatments:
                selected = group.loc[mask]
                raw_values = pd.to_numeric(selected[raw_col], errors="coerce")
                adj_values = pd.to_numeric(selected[adj_col], errors="coerce")
                rows.append({
                    "entry_convention": convention,
                    "horizon_sessions": horizon,
                    "treatment": treatment,
                    "candidate_rows": len(group),
                    "valid_outcomes": int(status_ok.sum()),
                    "prior_20s_events_in_valid": int((status_ok & prior_flags[20]).sum()),
                    "prior_50s_events_in_valid": int((status_ok & prior_flags[50]).sum()),
                    "prior_200s_events_in_valid": int((status_ok & prior_flags[200]).sum()),
                    "horizon_events_in_valid": int((status_ok & window_flags).sum()),
                    "prior_200s_and_horizon_events_in_valid": int(
                        (status_ok & prior_flags[200] & window_flags).sum()
                    ),
                    "selected_rows": int(mask.sum()),
                    "removed_from_valid": int(status_ok.sum() - mask.sum()),
                    "raw_return_count": int(raw_values.notna().sum()),
                    "adjusted_return_count": int(adj_values.notna().sum()),
                    "prior_flag_null_in_valid": int(
                        (status_ok & group.get(
                            "event_in_prior_200s",
                            pd.Series(np.nan, index=group.index)
                        ).isna()).sum()
                    ),
                    "window_flag_null_in_valid": int(
                        (status_ok & group.get(
                            window_col, pd.Series(np.nan, index=group.index)
                        ).isna()).sum()
                    ),
                })
    return pd.DataFrame(rows)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--fetch-actions", action="store_true",
        help="Read Yahoo corporate-action records for tickers with flagged events."
    )
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print("H5.9 POINT-IN-TIME PRICE-INTEGRITY STUDY")
    print("Source reports and price caches will not be modified.\n")

    candidates = load_candidates()
    print(f"Latest-run eligible candidate observations: {len(candidates):,}")
    print(f"Unique eligible tickers: {candidates['ticker'].nunique():,}")
    print(f"Latest report dates: {candidates['report_date'].nunique():,}")

    cache_by_ticker = {}
    missing = []
    for ticker in sorted(candidates["ticker"].unique()):
        path = CACHE_DIR / f"{ticker}_evaluation.parquet"
        if not path.exists():
            missing.append(ticker)
            continue
        df = load_cache(path)
        if df is not None:
            cache_by_ticker[ticker] = df
        else:
            missing.append(ticker)

    # Load other cache files as well for a universe-wide event inventory.
    for path in CACHE_DIR.glob("*_evaluation.parquet"):
        ticker = path.name[:-len("_evaluation.parquet")].upper()
        if ticker in cache_by_ticker:
            continue
        df = load_cache(path)
        if df is not None:
            cache_by_ticker[ticker] = df

    print(f"Usable cache histories: {len(cache_by_ticker):,}")
    print(f"Eligible tickers missing/unusable cache: {len(missing):,}")

    events = build_events(cache_by_ticker)
    events = attach_action_evidence(events, args.fetch_actions)
    events.to_csv(OUT_DIR / "price_integrity_events.csv", index=False)

    observations = build_observations(candidates, cache_by_ticker, events)
    observations.to_csv(OUT_DIR / "candidate_event_exposure_and_returns.csv", index=False)

    sma_validation = build_sma_validation(candidates, cache_by_ticker)
    sma_validation.to_csv(OUT_DIR / "candidate_sma50_sma200_validation.csv", index=False)

    sensitivity = make_sensitivity(observations)
    sensitivity.to_csv(OUT_DIR / "return_sensitivity.csv", index=False)

    event_filter_diagnostic = make_event_filter_diagnostic(observations)
    event_filter_diagnostic.to_csv(
        OUT_DIR / "event_filter_diagnostic.csv", index=False
    )

    # Compact event inventory by severity and event/action classification.
    if not events.empty:
        events.sort_values(
            ["close_jump_flag", "ratio_change_flag", "close_return_pct"],
            ascending=[False, False, False],
        ).to_csv(OUT_DIR / "price_integrity_events_sorted.csv", index=False)

    # Coverage and retention by entry convention.
    retention = []
    for convention, group in observations.groupby("entry_convention"):
        for h in HORIZONS:
            status = group[f"forward_{h}d_status"]
            retention.append({
                "entry_convention": convention,
                "horizon_sessions": h,
                "candidate_observations": len(group),
                "available_outcomes": int(status.eq("ok").sum()),
                "prior_20s_event": int(group.get("event_in_prior_20s", pd.Series(False, index=group.index)).fillna(False).sum()),
                "prior_50s_event": int(group.get("event_in_prior_50s", pd.Series(False, index=group.index)).fillna(False).sum()),
                "prior_200s_event": int(group.get("event_in_prior_200s", pd.Series(False, index=group.index)).fillna(False).sum()),
                "event_during_horizon": int(group[f"forward_{h}d_event_in_window"].fillna(False).sum()),
            })
    pd.DataFrame(retention).to_csv(OUT_DIR / "sample_retention.csv", index=False)

    print("\nEVENT INVENTORY")
    if events.empty:
        print("No flagged events found.")
    else:
        print(f"Flagged event rows: {len(events):,}")
        print(f"Close moves >=15%: {int(events['close_jump_flag'].sum()):,}")
        print(f"Adj Close moves >=15%: {int(events['adj_close_jump_flag'].sum()):,}")
        print(f"Adjustment ratio changes >=1%: {int(events['ratio_change_flag'].sum()):,}")
        if args.fetch_actions:
            print("Corporate-action lookups: see yahoo_corporate_actions.csv")

    print("\nRETURN SENSITIVITY")
    if not sensitivity.empty:
        show = sensitivity[
            sensitivity["treatment"].isin([
                "all_available", "exclude_prior_200s_events",
                "exclude_events_during_horizon",
                "exclude_prior_200s_and_horizon_events",
            ])
        ]
        print(show.to_string(index=False, float_format=lambda x: f"{x:,.3f}"))

    print("\nOUTPUT FILES")
    for path in sorted(OUT_DIR.glob("*.csv")):
        print(f"{path} ({path.stat().st_size:,} bytes)")
    print("\nAudit complete. Source reports and price caches were not modified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
