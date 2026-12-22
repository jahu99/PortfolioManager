"""Historical side-by-side comparison of existing BUY NEW vs early-entry engine.

Run from repository root:
    python -m analysis.buy_new_pipeline_comparison

Read-only: reads the SQLite database and local price parquet cache; writes CSV
reports under reports/research. It never changes production decisions or DB.
"""
from __future__ import annotations

import argparse
import re
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from analysis.early_entry_engine import (
    build_early_entry_signals,
    rank_daily_signals,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "portfolio_manager.db"
DEFAULT_CACHE = ROOT / "cache" / "prices"
DEFAULT_OUTPUT = ROOT / "reports" / "research"
COST_PER_ROUND_TRIP_PCT = 0.20
HORIZONS = (5, 10, 20)
MIN_HOLDOUT_DATES = 15
MIN_HOLDOUT_TRADES_PER_PIPELINE = 20
DEFAULT_START_DATE = "2026-06-01"
DEFAULT_HOLDOUT_START_DATE = "2026-11-25"


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--start-date", default=DEFAULT_START_DATE)
    parser.add_argument("--holdout-start-date", default=DEFAULT_HOLDOUT_START_DATE)
    parser.add_argument("--end-date", default=None)
    parser.add_argument("--slots", type=int, default=3)
    return parser.parse_args()


def load_price_cache(cache_dir: Path) -> dict[str, pd.DataFrame]:
    """Load available parquet price histories; prefer the longest history."""
    files = sorted(cache_dir.glob("*.parquet"))
    by_ticker: dict[str, tuple[int, Path]] = {}
    for path in files:
        stem = path.stem
        # Cache names are <ticker>_<period>.parquet; preserve ticker suffixes.
        match = re.match(r"^(.*)_(\d+(?:\.\d+)?[a-zA-Z]+)$", stem)
        if not match:
            continue
        ticker, period = match.groups()
        period_rank = {"2y": 5, "18mo": 4, "1y": 3, "6mo": 2, "3mo": 1}.get(
            period.lower(), 0
        )
        current = by_ticker.get(ticker.upper())
        if current is None or period_rank > current[0]:
            by_ticker[ticker.upper()] = (period_rank, path)

    histories = {}
    for ticker, (_, path) in by_ticker.items():
        try:
            frame = pd.read_parquet(path)
            if frame is None or frame.empty or "Close" not in frame.columns:
                continue
            frame.index = pd.to_datetime(frame.index)
            if getattr(frame.index, "tz", None) is not None:
                frame.index = frame.index.tz_localize(None)
            frame = frame[~frame.index.duplicated(keep="last")].sort_index()
            if len(frame) >= 200:
                histories[ticker] = frame
        except Exception as exc:
            print(f"CACHE_READ_ERROR {path.name}: {exc}")
    return histories


def load_existing_buy_new(db_path: Path) -> pd.DataFrame:
    """Load authoritative final BUY NEW decisions, deduplicated by recommendation."""
    if not db_path.exists():
        raise FileNotFoundError(f"Database not found: {db_path}")

    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as conn:
        tables = {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if not {"audit_decisions", "recommendations"}.issubset(tables):
            raise RuntimeError("Required audit_decisions/recommendations tables missing")

        ad_cols = {
            row[1] for row in conn.execute("PRAGMA table_info(audit_decisions)")
        }
        rec_cols = {
            row[1] for row in conn.execute("PRAGMA table_info(recommendations)")
        }
        required = {"recommendation_id", "final_action", "decision_stage"}
        missing = required - ad_cols
        if missing:
            raise RuntimeError(f"audit_decisions missing required columns: {sorted(missing)}")
        if not {"id", "date", "ticker"}.issubset(rec_cols):
            raise RuntimeError("recommendations needs id, date and ticker")

        ticker_expr = (
            "COALESCE(NULLIF(ad.ticker,''), r.ticker)"
            if "ticker" in ad_cols else "r.ticker"
        )
        query = f"""
            SELECT
                ad.recommendation_id AS recommendation_id,
                {ticker_expr} AS ticker,
                DATE(r.date) AS signal_date,
                ad.final_action AS final_action
            FROM audit_decisions ad
            JOIN recommendations r
              ON r.id = ad.recommendation_id
            WHERE UPPER(TRIM(ad.final_action)) = 'BUY NEW'
              AND UPPER(TRIM(ad.decision_stage)) = 'FINAL_PORTFOLIO_DECISION'
              AND ad.recommendation_id IS NOT NULL
            ORDER BY r.date, ad.recommendation_id
        """
        rows = pd.read_sql_query(query, conn)

    if rows.empty:
        raise RuntimeError("No authoritative final BUY NEW decisions found")

    rows["ticker"] = rows["ticker"].astype(str).str.strip().str.upper()
    rows["signal_date"] = pd.to_datetime(rows["signal_date"], errors="coerce")
    rows = rows.dropna(subset=["signal_date"])
    rows = rows[rows["ticker"].ne("") & rows["ticker"].ne("CASH")]
    rows = rows.drop_duplicates("recommendation_id", keep="last")
    rows = rows.drop_duplicates(["ticker", "signal_date"], keep="last")
    rows["Signal Date"] = rows["signal_date"].dt.strftime("%Y-%m-%d")
    rows["Ticker"] = rows["ticker"]
    rows["Pipeline"] = "EXISTING_BUY_NEW"
    return rows[["Ticker", "Signal Date", "Pipeline", "recommendation_id"]]


def evaluate_events(
    events: pd.DataFrame,
    histories: dict[str, pd.DataFrame],
) -> pd.DataFrame:
    """Enter at next session Open; exit at horizon close; compute MAE."""
    evaluated = []
    for record in events.to_dict("records"):
        ticker = str(record["Ticker"]).upper()
        history = histories.get(ticker)
        if history is None or history.empty or "Open" not in history or "Close" not in history:
            continue

        signal_date = pd.Timestamp(record["Signal Date"])
        dates = pd.to_datetime(history.index)
        future_positions = np.flatnonzero(dates > signal_date)
        if len(future_positions) == 0:
            continue
        entry_pos = int(future_positions[0])
        entry_price = pd.to_numeric(
            pd.Series([history.iloc[entry_pos]["Open"]]), errors="coerce"
        ).iloc[0]
        if pd.isna(entry_price) or entry_price <= 0:
            continue

        output = dict(record)
        output["Entry Date"] = dates[entry_pos].strftime("%Y-%m-%d")
        output["Entry Open"] = float(entry_price)

        for horizon in HORIZONS:
            exit_pos = entry_pos + horizon - 1
            if exit_pos >= len(history):
                output[f"{horizon}D Return %"] = np.nan
                output[f"{horizon}D Net Return %"] = np.nan
                output[f"{horizon}D MAE %"] = np.nan
                continue

            exit_price = pd.to_numeric(
                pd.Series([history.iloc[exit_pos]["Close"]]), errors="coerce"
            ).iloc[0]
            if pd.isna(exit_price) or exit_price <= 0:
                output[f"{horizon}D Return %"] = np.nan
                output[f"{horizon}D Net Return %"] = np.nan
                output[f"{horizon}D MAE %"] = np.nan
                continue

            gross = (float(exit_price) / float(entry_price) - 1) * 100
            window = history.iloc[entry_pos:exit_pos + 1]
            low = pd.to_numeric(window["Low"], errors="coerce").min() if "Low" in window else np.nan
            mae = (float(low) / float(entry_price) - 1) * 100 if pd.notna(low) else np.nan
            output[f"{horizon}D Return %"] = gross
            output[f"{horizon}D Net Return %"] = gross - COST_PER_ROUND_TRIP_PCT
            output[f"{horizon}D MAE %"] = mae

        evaluated.append(output)

    return pd.DataFrame(evaluated)


def make_candidate_events(
    histories: dict[str, pd.DataFrame],
    start_date: str | None,
    end_date: str | None,
    slots: int,
) -> pd.DataFrame:
    signals = []
    for i, (ticker, prices) in enumerate(histories.items(), 1):
        try:
            found = build_early_entry_signals(
                ticker, prices, start_date=start_date, end_date=end_date
            )
            if not found.empty:
                signals.append(found)
        except Exception as exc:
            print(f"ENGINE_ERROR {ticker}: {exc}")

        if i % 500 == 0:
            print(f"Processed price histories: {i}/{len(histories)}")

    if not signals:
        return pd.DataFrame()

    ranked = rank_daily_signals(pd.concat(signals, ignore_index=True), slots=slots)
    ranked["Pipeline"] = "EARLY_ENTRY"
    return ranked



def cap_daily_events(events: pd.DataFrame, slots: int) -> pd.DataFrame:
    """Apply the same maximum number of new selections per signal date."""
    if events.empty:
        return events.copy()
    order = ["Signal Date", "Daily Rank", "Ticker"] if "Daily Rank" in events.columns else ["Signal Date", "Ticker"]
    return events.sort_values(order, kind="mergesort").groupby("Signal Date", sort=False).head(int(slots)).copy()


def simulate_funded_portfolio(events, histories, horizon, slots=3, initial_capital=100000.0):
    """Fixed-capital ledger: next-session Open entry, horizon Close exit, 20bp round-trip cost."""
    if events.empty or slots < 1:
        return {"trades": 0, "total_return_pct": np.nan, "max_drawdown_pct": np.nan,
                "ending_equity": np.nan, "skipped_no_slot": 0, "skipped_no_cash": 0}
    calendars = sorted({pd.Timestamp(d) for frame in histories.values() for d in frame.index})
    calendar_set = set(calendars)
    schedule = {}
    for row in events.to_dict("records"):
        entry_date = pd.Timestamp(row.get("Entry Date"))
        if pd.notna(entry_date) and entry_date in calendar_set:
            schedule.setdefault(entry_date, []).append(row)
    cash = float(initial_capital)
    slot_value = float(initial_capital) / int(slots)
    positions, equity_rows = [], []
    completed = skipped_no_slot = skipped_no_cash = 0
    for date in calendars:
        # Entries occur at the Open; exits occur at the Close. Do not reuse
        # proceeds from a same-day exit to fund an entry at that day's Open.
        todays = sorted(schedule.get(date, []), key=lambda r: (int(r.get("Daily Rank", 999999)), str(r.get("Ticker", ""))))
        for row in todays:
            if len(positions) >= slots:
                skipped_no_slot += 1
                continue
            ticker = str(row["Ticker"]).upper()
            history = histories.get(ticker)
            if history is None or date not in history.index:
                continue
            dates = pd.DatetimeIndex(history.index)
            entry_pos = int(dates.get_loc(date))
            exit_pos = entry_pos + int(horizon) - 1
            if exit_pos >= len(history):
                continue
            entry_price = float(history.iloc[entry_pos]["Open"])
            if not np.isfinite(entry_price) or entry_price <= 0:
                continue
            notional = min(slot_value, cash)
            if notional <= 0:
                skipped_no_cash += 1
                continue
            cash -= notional
            positions.append({"ticker": ticker, "shares": notional / entry_price,
                              "notional": notional, "exit_date": pd.Timestamp(dates[exit_pos])})
        remaining = []
        for pos in positions:
            if pos["exit_date"] <= date:
                close = float(histories[pos["ticker"]].loc[pos["exit_date"], "Close"])
                proceeds = pos["shares"] * close
                cash += proceeds - pos["notional"] * COST_PER_ROUND_TRIP_PCT / 100.0
                completed += 1
            else:
                remaining.append(pos)
        positions = remaining
        market_value = 0.0
        for pos in positions:
            hist = histories[pos["ticker"]]
            available = hist.loc[hist.index <= date]
            if not available.empty:
                market_value += pos["shares"] * float(available.iloc[-1]["Close"])
        equity_rows.append((date, cash + market_value))
    if not equity_rows:
        return {"trades": completed, "total_return_pct": np.nan, "max_drawdown_pct": np.nan,
                "ending_equity": np.nan, "skipped_no_slot": skipped_no_slot,
                "skipped_no_cash": skipped_no_cash}
    equity = pd.Series([v for _, v in equity_rows], index=[d for d, _ in equity_rows], dtype=float)
    dd = equity / equity.cummax() - 1
    return {"trades": completed, "total_return_pct": (equity.iloc[-1] / initial_capital - 1) * 100,
            "max_drawdown_pct": float(dd.min() * 100), "ending_equity": float(equity.iloc[-1]),
            "skipped_no_slot": skipped_no_slot, "skipped_no_cash": skipped_no_cash}


def build_portfolio_scorecard(baseline, candidate, histories, slots, initial_capital=100000.0):
    rows = []
    for horizon in HORIZONS:
        for label, events in (("EXISTING_BUY_NEW", baseline), ("EARLY_ENTRY", candidate)):
            result = simulate_funded_portfolio(events, histories, horizon, slots, initial_capital)
            rows.append({"Pipeline": label, "Exit Horizon Sessions": horizon,
                         "Initial Capital": initial_capital, "Concurrent Position Slots": slots,
                         "Completed Trades": result["trades"], "Ending Equity": result["ending_equity"],
                         "Total Return %": result["total_return_pct"],
                         "Maximum Drawdown %": result["max_drawdown_pct"],
                         "Skipped - No Free Slot": result["skipped_no_slot"],
                         "Skipped - Insufficient Cash": result["skipped_no_cash"]})
    return pd.DataFrame(rows)


def bootstrap_block_ci(
    values: pd.Series,
    seed: int = 42,
    reps: int = 3000,
    block_length: int = 20,
):
    """Circular moving-block bootstrap preserving short-run return dependence."""
    clean = pd.to_numeric(values, errors="coerce").dropna().to_numpy(dtype=float)
    n = len(clean)
    if n < 2:
        return np.nan, np.nan
    block_length = max(1, min(int(block_length), n))
    rng = np.random.default_rng(seed)
    blocks_needed = int(np.ceil(n / block_length))
    samples = np.empty((reps, n), dtype=float)
    offsets = np.arange(block_length)
    for i in range(reps):
        starts = rng.integers(0, n, size=blocks_needed)
        indices = np.concatenate(
            [(start + offsets) % n for start in starts]
        )[:n]
        samples[i] = clean[indices]
    means = samples.mean(axis=1)
    return float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))


def build_candidate_characteristic_diagnostics(events: pd.DataFrame) -> pd.DataFrame:
    """Descriptive outcome breakdowns; not a threshold-optimisation procedure."""
    if events.empty:
        return pd.DataFrame()
    definitions = {
        "Score Improvement 5D": [
            ("8–9.99", lambda s: s.ge(8) & s.lt(10)),
            ("10–14.99", lambda s: s.ge(10) & s.lt(15)),
            ("15+", lambda s: s.ge(15)),
        ],
        "Volume Participation": [
            ("1.05–1.19", lambda s: s.ge(1.05) & s.lt(1.2)),
            ("1.20–1.49", lambda s: s.ge(1.2) & s.lt(1.5)),
            ("1.50+", lambda s: s.ge(1.5)),
        ],
        "Return 5D %": [
            ("0–1.99", lambda s: s.ge(0) & s.lt(2)),
            ("2–4.99", lambda s: s.ge(2) & s.lt(5)),
            ("5–8", lambda s: s.ge(5) & s.le(8)),
        ],
        "Extension SMA50 %": [
            ("0–2.99", lambda s: s.lt(3)),
            ("3–5.99", lambda s: s.ge(3) & s.lt(6)),
            ("6–8", lambda s: s.ge(6) & s.le(8)),
        ],
        "RSI": [
            ("40–49.99", lambda s: s.ge(40) & s.lt(50)),
            ("50–59.99", lambda s: s.ge(50) & s.lt(60)),
            ("60–75", lambda s: s.ge(60) & s.le(75)),
        ],
        "Return 20D %": [
            ("≤0", lambda s: s.le(0)),
            ("0.01–5", lambda s: s.gt(0) & s.le(5)),
            (">5–12", lambda s: s.gt(5) & s.le(12)),
        ],
    }
    rows = []
    for feature, buckets in definitions.items():
        values = pd.to_numeric(events[feature], errors="coerce")
        for bucket, predicate in buckets:
            subset = events.loc[predicate(values)]
            row = {"Feature": feature, "Bucket": bucket, "Trades": len(subset)}
            for horizon in HORIZONS:
                returns = pd.to_numeric(
                    subset.get(f"{horizon}D Net Return %", pd.Series(dtype=float)),
                    errors="coerce",
                ).dropna()
                row[f"{horizon}D Mean Net %"] = float(returns.mean()) if len(returns) else np.nan
                row[f"{horizon}D Win Rate %"] = (
                    float((returns > 0).mean() * 100) if len(returns) else np.nan
                )
                mae = pd.to_numeric(
                    subset.get(f"{horizon}D MAE %", pd.Series(dtype=float)),
                    errors="coerce",
                ).dropna()
                row[f"{horizon}D Mean MAE %"] = float(mae.mean()) if len(mae) else np.nan
            rows.append(row)
    return pd.DataFrame(rows)


def daily_returns(events: pd.DataFrame, dates: list[str], horizon: int) -> pd.Series:
    """Equal-weight daily cohort return; dates without a candidate are cash (0%)."""
    if events.empty:
        return pd.Series(0.0, index=dates)
    col = f"{horizon}D Net Return %"
    grouped = events.groupby("Signal Date")[col].mean()
    return pd.Series(
        {date: float(grouped.get(date, 0.0)) for date in dates},
        dtype=float,
    )


def build_scorecard(
    baseline: pd.DataFrame,
    candidate: pd.DataFrame,
    holdout_start_date: str,
    evaluation_dates: list[str],
) -> tuple[pd.DataFrame, str]:
    if baseline.empty:
        raise RuntimeError("No baseline BUY NEW rows to compare")
    all_dates = sorted(set(evaluation_dates))
    if len(all_dates) < 10:
        raise RuntimeError(f"Insufficient signal-date coverage: {len(all_dates)} dates")

    holdout_dates = [date for date in all_dates if date >= holdout_start_date]
    if not holdout_dates:
        raise RuntimeError("No chronological holdout dates available")

    metrics = []
    for segment, dates in (("ALL", all_dates), ("HOLDOUT", holdout_dates)):
        base_seg = baseline[baseline["Signal Date"].isin(dates)]
        cand_seg = candidate[candidate["Signal Date"].isin(dates)] if not candidate.empty else candidate
        for horizon in HORIZONS:
            b = pd.to_numeric(base_seg.get(f"{horizon}D Net Return %", pd.Series(dtype=float)), errors="coerce").dropna()
            c = pd.to_numeric(cand_seg.get(f"{horizon}D Net Return %", pd.Series(dtype=float)), errors="coerce").dropna()
            base_daily = daily_returns(base_seg, dates, horizon)
            cand_daily = daily_returns(cand_seg, dates, horizon)
            excess = cand_daily - base_daily
            ci_low, ci_high = bootstrap_block_ci(excess, block_length=20)
            metrics.append({
                "Segment": segment,
                "Horizon": f"{horizon}D",
                "Existing Trades": int(b.count()),
                "New Trades": int(c.count()),
                "Trading Sessions": len(dates),
                "Existing Mean Net %": float(b.mean()) if len(b) else np.nan,
                "New Mean Net %": float(c.mean()) if len(c) else np.nan,
                "Existing Win Rate %": float((b > 0).mean() * 100) if len(b) else np.nan,
                "New Win Rate %": float((c > 0).mean() * 100) if len(c) else np.nan,
                "Existing Mean MAE %": float(pd.to_numeric(base_seg.get(f"{horizon}D MAE %", pd.Series(dtype=float)), errors="coerce").mean()),
                "New Mean MAE %": float(pd.to_numeric(cand_seg.get(f"{horizon}D MAE %", pd.Series(dtype=float)), errors="coerce").mean()),
                "Daily Mean Excess pp": float(excess.mean()),
                "Daily Excess 95% CI Low pp": ci_low,
                "Daily Excess 95% CI High pp": ci_high,
            })

    scorecard = pd.DataFrame(metrics)
    hold = scorecard[scorecard["Segment"].eq("HOLDOUT")].set_index("Horizon")
    enough = (
        len(holdout_dates) >= MIN_HOLDOUT_DATES
        and all(int(hold.loc[f"{h}D", "Existing Trades"]) >= MIN_HOLDOUT_TRADES_PER_PIPELINE for h in HORIZONS)
        and all(int(hold.loc[f"{h}D", "New Trades"]) >= MIN_HOLDOUT_TRADES_PER_PIPELINE for h in HORIZONS)
    )
    if not enough:
        verdict = "INSUFFICIENT EVIDENCE"
    else:
        positive_20d_ci = hold.loc["20D", "Daily Excess 95% CI Low pp"] > 0
        nonnegative_short = (
            hold.loc["5D", "Daily Mean Excess pp"] >= 0
            and hold.loc["10D", "Daily Mean Excess pp"] >= 0
        )
        mae_not_materially_worse = (
            hold.loc["20D", "New Mean MAE %"]
            >= hold.loc["20D", "Existing Mean MAE %"] - 1.0
        )
        verdict = (
            "REPLACE CANDIDATE PASSES RESEARCH GATE"
            if positive_20d_ci and nonnegative_short and mae_not_materially_worse
            else "DO NOT REPLACE"
        )
    return scorecard, verdict


def main():
    args = parse_args()
    print("BUY NEW PIPELINE SIDE-BY-SIDE HISTORICAL TEST")
    print(f"Database: {args.db}")
    print(f"Price cache: {args.cache_dir}")
    print(f"Round-trip cost: {COST_PER_ROUND_TRIP_PCT:.2f}%")
    print(f"Historical start: {args.start_date}")
    print(f"Untouched holdout start: {args.holdout_start_date}")

    histories = load_price_cache(args.cache_dir)
    print(f"Readable ticker histories: {len(histories)}")
    print("UNIVERSE LIMITATION: current local cache only; historical constituents/delistings are not established.")
    print("PORTFOLIO MODEL: $100,000 initial capital; equal slot sizing; maximum concurrent slots; next-session Open entry; fixed-horizon Close exit.")
    if not histories:
        raise RuntimeError("No usable parquet price histories found")

    baseline_raw = load_existing_buy_new(args.db)
    if args.start_date:
        baseline_raw = baseline_raw[baseline_raw["Signal Date"] >= args.start_date]
    if args.end_date:
        baseline_raw = baseline_raw[baseline_raw["Signal Date"] <= args.end_date]

    candidate_raw = make_candidate_events(
        histories, args.start_date, args.end_date, args.slots
    )

    # These are already authoritative FINAL_PORTFOLIO_DECISION BUY NEW rows.
    # Do not re-cap or alphabetically discard any: preserve the production ledger.
    daily_baseline_counts = baseline_raw.groupby("Signal Date").size()
    over_cap_dates = int((daily_baseline_counts > args.slots).sum())
    print(
        f"Baseline governance check: max final BUY NEW/date="
        f"{int(daily_baseline_counts.max())}; dates above {args.slots} slots={over_cap_dates}"
    )
    baseline = evaluate_events(baseline_raw, histories)
    candidate = evaluate_events(candidate_raw, histories)

    if baseline.empty:
        raise RuntimeError("Baseline decisions could not be matched to price histories")
    if candidate.empty:
        raise RuntimeError("Early-entry engine produced no selected candidates")

    evaluation_dates = sorted({
        pd.Timestamp(date).strftime("%Y-%m-%d")
        for frame in histories.values()
        for date in frame.index
        if (not args.start_date or pd.Timestamp(date) >= pd.Timestamp(args.start_date))
        and (not args.end_date or pd.Timestamp(date) <= pd.Timestamp(args.end_date))
    })
    scorecard, verdict = build_scorecard(
        baseline, candidate, args.holdout_start_date, evaluation_dates
    )
    characteristic_diagnostics = build_candidate_characteristic_diagnostics(candidate)
    portfolio_scorecard = build_portfolio_scorecard(
        baseline, candidate, histories, args.slots
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    baseline.to_csv(args.output_dir / "buy_new_existing_events.csv", index=False)
    candidate.to_csv(args.output_dir / "buy_new_early_entry_events.csv", index=False)
    scorecard.to_csv(args.output_dir / "buy_new_pipeline_signal_scorecard.csv", index=False)
    portfolio_scorecard.to_csv(
        args.output_dir / "buy_new_pipeline_funded_portfolio_scorecard.csv",
        index=False,
    )
    characteristic_diagnostics.to_csv(
        args.output_dir / "buy_new_candidate_characteristic_diagnostics.csv",
        index=False,
    )

    print("\nCOHORT COUNTS")
    print(f"Existing BUY NEW events evaluated: {len(baseline)}")
    print(f"Early-entry selections evaluated: {len(candidate)}")
    print(f"Existing signal dates: {baseline['Signal Date'].nunique()}")
    print(f"Early-entry signal dates: {candidate['Signal Date'].nunique()}")
    print(f"Evaluation trading sessions: {len(evaluation_dates)}")
    print("\nSCORECARD")
    print(scorecard.round(3).to_string(index=False))
    print(f"\nVERDICT: {verdict}")
    print("\nFUNDED PORTFOLIO SCORECARD")
    print(portfolio_scorecard.round(3).to_string(index=False))
    print("\nEARLY-ENTRY CHARACTERISTIC DIAGNOSTICS")
    print(characteristic_diagnostics.round(3).to_string(index=False))
    print("NOTE: simplified fixed-slot ledger; it is not the production capital allocator.")
    print(f"Reports: {args.output_dir}")


if __name__ == "__main__":
    main()
