import sqlite3

import pandas as pd

from analysis.early_momentum_alternatives import rank_pipeline_candidates
from analysis.buy_new_early_momentum_research import load_latest_run_baseline


def test_each_pipeline_selects_max_three_and_only_first_ticker_trigger():
    rows = []
    for ticker, score in [
        ("AAA", 0.9), ("BBB", 0.8), ("CCC", 0.7), ("DDD", 0.6),
    ]:
        rows.append({
            "Ticker": ticker, "Signal Date": "2026-10-01",
            "Acceleration Eligible": True, "Breakout Eligible": True,
            "Acceleration Score": score, "Breakout Score": score,
            "Hybrid Score": score, "ACCEL5": score, "VOL_RATIO": 1.2,
            "BREAK20": score, "SMA50_SLOPE": 1.0,
            "Extension Penalty": 0.2,
        })
    # A later event for AAA must not create a repeat entry.
    repeat = dict(rows[0])
    repeat["Signal Date"] = "2026-10-02"
    rows.append(repeat)
    selected = rank_pipeline_candidates(pd.DataFrame(rows), slots=3)
    assert set(selected) == {
        "MOMENTUM_ACCELERATION", "TREND_INITIATION", "HYBRID"
    }
    for frame in selected.values():
        assert frame.groupby("Signal Date").size().max() <= 3
        assert frame["Ticker"].is_unique
        assert "AAA" in frame["Ticker"].tolist()


def test_baseline_uses_latest_completed_preproduction_run_and_labels_unlinked(tmp_path):
    db = tmp_path / "audit.db"
    with sqlite3.connect(db) as conn:
        conn.executescript("""
        CREATE TABLE audit_runs (
            id INTEGER PRIMARY KEY, run_id TEXT, run_date TEXT,
            environment TEXT, status TEXT, created_at TEXT
        );
        CREATE TABLE audit_decisions (
            id INTEGER PRIMARY KEY, audit_run_id INTEGER,
            recommendation_id INTEGER, ticker TEXT, final_action TEXT,
            decision_stage TEXT
        );
        CREATE TABLE recommendations (
            id INTEGER PRIMARY KEY, date TEXT, ticker TEXT
        );
        INSERT INTO recommendations VALUES (1, '2026-10-01', 'AAA');
        INSERT INTO audit_runs VALUES
            (1, 'old', '2026-10-01', 'pre-production', 'COMPLETED', '2026-10-01T09:00:00Z'),
            (2, 'latest', '2026-10-01', 'pre-production', 'COMPLETED', '2026-10-01T17:00:00Z'),
            (3, 'prod', '2026-10-01', 'production', 'COMPLETED', '2026-10-01T18:00:00Z');
        INSERT INTO audit_decisions VALUES
            (1, 1, 1, 'AAA', 'BUY NEW', 'FINAL_PORTFOLIO_DECISION'),
            (2, 2, 1, 'AAA', 'BUY NEW', 'FINAL_PORTFOLIO_DECISION'),
            (3, 2, NULL, 'BBB', 'BUY NEW', 'FINAL_PORTFOLIO_DECISION'),
            (4, 3, 1, 'AAA', 'BUY NEW', 'FINAL_PORTFOLIO_DECISION');
        """)
    baseline, raw = load_latest_run_baseline(db)
    assert set(raw["run_id"]) == {"latest"}
    assert len(raw) == 2
    assert raw["recommendation_id"].isna().sum() == 1
    unlinked = baseline[baseline["Ticker"].eq("BBB")].iloc[0]
    assert unlinked["Signal Date"] == "2026-10-01"
    assert unlinked["date_basis"] == "AUDIT_RUN_DATE"
    assert set(baseline["Ticker"]) == {"AAA", "BBB"}
