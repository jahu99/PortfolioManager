"""Corrected latest-run baseline vs three early-entry research rankers.

Read-only against SQLite; reads local parquet cache; writes CSV research reports.
"""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

import pandas as pd

from analysis.buy_new_pipeline_comparison import (
    DEFAULT_CACHE, DEFAULT_DB, DEFAULT_OUTPUT, COST_PER_ROUND_TRIP_PCT,
    HORIZONS, evaluate_events, load_price_cache, simulate_funded_portfolio,
    bootstrap_block_ci,
)
from analysis.early_momentum_alternatives import (
    build_raw_pipeline_candidates, rank_pipeline_candidates,
)


def load_latest_run_baseline(db_path: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Latest completed pre-production run/date; preserve unlinked decisions with run date."""
    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as conn:
        query = """
        WITH ranked_runs AS (
            SELECT ar.id, ar.run_id, DATE(ar.run_date) AS run_date,
                   ar.created_at, ar.status, ar.environment,
                   ROW_NUMBER() OVER (
                       PARTITION BY DATE(ar.run_date)
                       ORDER BY ar.created_at DESC, ar.id DESC
                   ) AS run_rank
            FROM audit_runs ar
            WHERE LOWER(ar.environment) = 'pre-production'
              AND UPPER(ar.status) = 'COMPLETED'
        ),
        latest AS (
            SELECT * FROM ranked_runs WHERE run_rank = 1
        )
        SELECT l.id AS audit_run_id, l.run_id, l.run_date, l.created_at,
               ad.id AS audit_decision_id, ad.recommendation_id,
               COALESCE(NULLIF(TRIM(ad.ticker), ''), r.ticker) AS ticker,
               DATE(r.date) AS recommendation_date,
               l.run_date AS signal_date,
               'AUDIT_RUN_DATE' AS date_basis,
               ad.final_action
        FROM latest l
        JOIN audit_decisions ad ON ad.audit_run_id = l.id
        LEFT JOIN recommendations r ON r.id = ad.recommendation_id
        WHERE UPPER(TRIM(ad.final_action)) = 'BUY NEW'
          AND UPPER(TRIM(ad.decision_stage)) = 'FINAL_PORTFOLIO_DECISION'
        ORDER BY l.run_date, ad.id
        """
        rows = pd.read_sql_query(query, conn)
    if rows.empty:
        raise RuntimeError("No latest-run final BUY NEW decisions found.")
    rows["ticker"] = rows["ticker"].astype(str).str.strip().str.upper()
    rows["signal_date"] = pd.to_datetime(rows["signal_date"], errors="coerce")
    rows["recommendation_date"] = pd.to_datetime(rows["recommendation_date"], errors="coerce")
    rows = rows.dropna(subset=["signal_date"])
    rows = rows[rows["ticker"].ne("") & rows["ticker"].ne("CASH")]
    raw_audit = rows.copy()
    rows = rows.drop_duplicates(["ticker", "signal_date"], keep="last")
    rows["Ticker"] = rows["ticker"]
    rows["Signal Date"] = rows["signal_date"].dt.strftime("%Y-%m-%d")
    rows["Pipeline"] = "EXISTING_BUY_NEW"
    rows["Daily Rank"] = rows.groupby("Signal Date").cumcount() + 1
    return rows, raw_audit


def evaluate_pipeline(events: pd.DataFrame, histories: dict) -> pd.DataFrame:
    if events.empty:
        return pd.DataFrame()
    evaluated = evaluate_events(events, histories)
    return evaluated


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT / "early_momentum_alternatives")
    parser.add_argument("--start-date", default="2026-06-01")
    parser.add_argument("--end-date", default=None)
    parser.add_argument("--slots", type=int, default=3)
    parser.add_argument("--cooldown-sessions", type=int, default=20)
    args = parser.parse_args()

    histories = load_price_cache(args.cache_dir)
    if not histories:
        raise RuntimeError(f"No usable price histories in {args.cache_dir}")
    baseline_raw, audit_rows = load_latest_run_baseline(args.db)
    baseline_raw = baseline_raw[
        baseline_raw["Signal Date"].ge(args.start_date)
        & (True if not args.end_date else baseline_raw["Signal Date"].le(args.end_date))
    ].copy()
    baseline = evaluate_pipeline(baseline_raw, histories)

    raw_candidates = build_raw_pipeline_candidates(
        histories, start_date=args.start_date, end_date=args.end_date
    )
    ranked = rank_pipeline_candidates(
        raw_candidates, slots=args.slots,
        cooldown_sessions=args.cooldown_sessions,
    )
    ranked_no_cooldown = rank_pipeline_candidates(
        raw_candidates, slots=args.slots, cooldown_sessions=0,
    )
    evaluated = {
        name: evaluate_pipeline(events, histories)
        for name, events in ranked.items()
    }
    evaluated_no_cooldown = {
        name: evaluate_pipeline(events, histories)
        for name, events in ranked_no_cooldown.items()
    }

    # Comparison uses a common trading-session calendar; a date without a signal is cash/zero.
    calendar = sorted({
        pd.Timestamp(d).strftime("%Y-%m-%d")
        for frame in histories.values() for d in frame.index
        if pd.Timestamp(d) >= pd.Timestamp(args.start_date)
        and (not args.end_date or pd.Timestamp(d) <= pd.Timestamp(args.end_date))
    })
    summary = []
    overlap_rows = []
    portfolio_rows = []
    for horizon in HORIZONS:
        result = simulate_funded_portfolio(baseline, histories, horizon, args.slots)
        portfolio_rows.append({"Pipeline": "EXISTING_BUY_NEW", "Horizon": horizon, **result})

    cooldown_diagnostics = []
    for name, events in ranked.items():
        no_cooldown = ranked_no_cooldown[name]
        cooldown_diagnostics.append({
            "Pipeline": name,
            "No Cooldown Selections": len(no_cooldown),
            "Cooldown Selections": len(events),
            "Selections Removed By Cooldown": len(no_cooldown) - len(events),
            "No Cooldown Unique Tickers": no_cooldown["Ticker"].nunique() if not no_cooldown.empty else 0,
            "Cooldown Unique Tickers": events["Ticker"].nunique() if not events.empty else 0,
        })

    baseline_keys = set(zip(baseline.get("Ticker", []), baseline.get("Signal Date", [])))
    for name, events in evaluated.items():
        candidate_keys = set(zip(events.get("Ticker", []), events.get("Signal Date", [])))
        common = len(baseline_keys & candidate_keys)
        union = len(baseline_keys | candidate_keys)
        overlap_rows.append({
            "Pipeline": name, "Baseline Selections": len(baseline_keys),
            "Candidate Selections": len(candidate_keys), "Same Ticker-Date": common,
            "Replacement Rate %": (1 - common / len(candidate_keys)) * 100 if candidate_keys else None,
            "Jaccard %": common / union * 100 if union else None,
        })
        for horizon in HORIZONS:
            b = pd.to_numeric(baseline.get(f"{horizon}D Net Return %", pd.Series(dtype=float)), errors="coerce").dropna()
            c = pd.to_numeric(events.get(f"{horizon}D Net Return %", pd.Series(dtype=float)), errors="coerce").dropna()
            base_daily = baseline.groupby("Signal Date")[f"{horizon}D Net Return %"].mean() if not baseline.empty else pd.Series(dtype=float)
            cand_daily = events.groupby("Signal Date")[f"{horizon}D Net Return %"].mean() if not events.empty else pd.Series(dtype=float)
            excess = pd.Series(
                [float(cand_daily.get(d, 0.0) - base_daily.get(d, 0.0)) for d in calendar],
                dtype=float,
            )
            lo, hi = bootstrap_block_ci(excess, block_length=20)
            summary.append({
                "Segment": "ALL", "Pipeline": name, "Horizon": f"{horizon}D",
                "Baseline Trades": len(b), "Candidate Trades": len(c),
                "Baseline Mean Net %": b.mean() if len(b) else None,
                "Candidate Mean Net %": c.mean() if len(c) else None,
                "Baseline Win Rate %": (b.gt(0).mean() * 100) if len(b) else None,
                "Candidate Win Rate %": (c.gt(0).mean() * 100) if len(c) else None,
                "Daily Mean Excess pp": excess.mean() if len(excess) else None,
                "Daily Excess 95% CI Low pp": lo, "Daily Excess 95% CI High pp": hi,
                "Trading Sessions": len(calendar),
            })
        for horizon in HORIZONS:
            result = simulate_funded_portfolio(events, histories, horizon, args.slots)
            portfolio_rows.append({
                "Pipeline": name, "Horizon": horizon, **result,
            })
            no_cooldown_result = simulate_funded_portfolio(
                evaluated_no_cooldown[name], histories, horizon, args.slots
            )
            portfolio_rows.append({
                "Pipeline": f"{name}_NO_COOLDOWN",
                "Horizon": horizon, **no_cooldown_result,
            })

    # Keep the chronological holdout separate; do not tune on these dates.
    holdout_start = "2026-11-25"
    for segment, lower, upper in (
        ("DEVELOPMENT", args.start_date, holdout_start),
        ("HOLDOUT", holdout_start, args.end_date),
    ):
        segment_dates = [d for d in calendar if d >= lower and (upper is None or d < upper)]
        if not segment_dates:
            continue
        base_seg = baseline[baseline["Signal Date"].isin(segment_dates)]
        for name, full_events in evaluated.items():
            events = full_events[full_events["Signal Date"].isin(segment_dates)]
            for horizon in HORIZONS:
                b = pd.to_numeric(base_seg.get(f"{horizon}D Net Return %", pd.Series(dtype=float)), errors="coerce").dropna()
                c = pd.to_numeric(events.get(f"{horizon}D Net Return %", pd.Series(dtype=float)), errors="coerce").dropna()
                base_daily = base_seg.groupby("Signal Date")[f"{horizon}D Net Return %"].mean() if not base_seg.empty else pd.Series(dtype=float)
                cand_daily = events.groupby("Signal Date")[f"{horizon}D Net Return %"].mean() if not events.empty else pd.Series(dtype=float)
                excess = pd.Series([float(cand_daily.get(d, 0.0) - base_daily.get(d, 0.0)) for d in segment_dates], dtype=float)
                lo, hi = bootstrap_block_ci(excess, block_length=20)
                summary.append({
                    "Segment": segment, "Pipeline": name, "Horizon": f"{horizon}D",
                    "Baseline Trades": len(b), "Candidate Trades": len(c),
                    "Baseline Mean Net %": b.mean() if len(b) else None,
                    "Candidate Mean Net %": c.mean() if len(c) else None,
                    "Baseline Win Rate %": (b.gt(0).mean() * 100) if len(b) else None,
                    "Candidate Win Rate %": (c.gt(0).mean() * 100) if len(c) else None,
                    "Daily Mean Excess pp": excess.mean() if len(excess) else None,
                    "Daily Excess 95% CI Low pp": lo, "Daily Excess 95% CI High pp": hi,
                    "Trading Sessions": len(segment_dates),
                })
    args.output_dir.mkdir(parents=True, exist_ok=True)
    baseline.to_csv(args.output_dir / "corrected_latest_run_baseline.csv", index=False)
    audit_rows.to_csv(args.output_dir / "latest_run_audit_decisions_raw.csv", index=False)
    raw_candidates.to_csv(args.output_dir / "early_momentum_raw_candidates.csv", index=False)
    for name, frame in evaluated.items():
        frame.to_csv(args.output_dir / f"{name.lower()}_selected_events.csv", index=False)
        evaluated_no_cooldown[name].to_csv(
            args.output_dir / f"{name.lower()}_no_cooldown_events.csv", index=False
        )
    pd.DataFrame(cooldown_diagnostics).to_csv(
        args.output_dir / "cooldown_selection_diagnostics.csv", index=False
    )
    pd.DataFrame(overlap_rows).to_csv(args.output_dir / "selection_replacement_diagnostics.csv", index=False)
    pd.DataFrame(summary).to_csv(args.output_dir / "pipeline_return_comparison.csv", index=False)
    pd.DataFrame(portfolio_rows).to_csv(args.output_dir / "funded_portfolio_comparison.csv", index=False)

    print("LATEST-RUN BASELINE AUDIT")
    print(f"Latest-run dates containing BUY NEW: {audit_rows['run_date'].nunique()}")
    print(f"Raw final BUY NEW audit rows: {len(audit_rows)}")
    print(f"Linked recommendation rows: {audit_rows['recommendation_id'].notna().sum()}")
    print(f"Unlinked rows (date uses audit run date): {(audit_rows['recommendation_id'].isna()).sum()}")
    print(f"Unique baseline ticker/date selections: {len(baseline_raw)}")
    print(f"Dates over {args.slots} selections after ticker/date dedup: "
          f"{int((baseline_raw.groupby('Signal Date').size() > args.slots).sum())}")
    print(f"Readable price histories: {len(histories)}")
    print(f"Raw candidate ticker/date rows: {len(raw_candidates)}")
    print(f"Raw candidate unique tickers: {raw_candidates['Ticker'].nunique() if not raw_candidates.empty else 0}")
    print(f"Raw candidate signal dates: {raw_candidates['Signal Date'].nunique() if not raw_candidates.empty else 0}")
    print(f"Re-entry cooldown: {args.cooldown_sessions} trading sessions")
    print("\nCOOLDOWN DIAGNOSTICS (zero cooldown vs configured cooldown)")
    print(pd.DataFrame(cooldown_diagnostics).to_string(index=False))
    print("\nSELECTION REPLACEMENT")
    print(pd.DataFrame(overlap_rows).round(2).to_string(index=False))
    print("\nRETURN COMPARISON")
    print(pd.DataFrame(summary).round(3).to_string(index=False))
    print("\nFUNDED PORTFOLIO")
    print(pd.DataFrame(portfolio_rows).round(3).to_string(index=False))
    print(f"\nRound-trip costs: {COST_PER_ROUND_TRIP_PCT:.2f}% | slots: {args.slots}")
    print("Research only; price-cache universe is not survivorship-bias-free.")
    print(f"Reports: {args.output_dir}")


if __name__ == "__main__":
    main()
