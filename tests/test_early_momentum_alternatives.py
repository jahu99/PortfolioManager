import sqlite3

import pandas as pd

from analysis.early_momentum_alternatives import rank_pipeline_candidates
from analysis.buy_new_early_momentum_research import load_latest_run_baseline


def test_each_pipeline_selects_daily_top_three_and_respects_reentry_cooldown():
    rows = []
    for ticker, score in [
        ("AAA", 0.9), ("BBB", 0.8), ("CCC", 0.7), ("DDD", 0.6),
    ]:
        rows.append({
            "Ticker": ticker, "Signal Date": "2026-10-01",
            "Trading Session": 0,
            "Acceleration Eligible": True, "Breakout Eligible": True,
            "Acceleration Score": score, "Breakout Score": score,
            "Hybrid Score": score, "ACCEL5": score, "VOL_RATIO": 1.2,
            "BREAK20": score, "SMA50_SLOPE": 1.0,
            "Extension Penalty": 0.2,
        })
    repeat = dict(rows[0])
    repeat["Signal Date"] = "2026-10-15"
    repeat["Trading Session"] = 10
    rows.append(repeat)
    reentry = dict(rows[0])
    reentry["Signal Date"] = "2026-11-02"
    reentry["Trading Session"] = 21
    rows.append(reentry)

    selected = rank_pipeline_candidates(pd.DataFrame(rows), slots=3, cooldown_sessions=20)
    assert set(selected) == {
        "MOMENTUM_ACCELERATION", "TREND_INITIATION", "HYBRID"
    }
    for frame in selected.values():
        assert frame.groupby("Signal Date").size().max() <= 3
        aaa_dates = frame.loc[frame["Ticker"].eq("AAA"), "Signal Date"].tolist()
        assert aaa_dates == ["2026-10-01", "2026-11-02"]
        assert frame.loc[frame["Signal Date"].eq("2026-10-01"), "Ticker"].tolist() == [
            "AAA", "BBB", "CCC"
        ]


def test_candidate_builder_accepts_short_valid_history_and_excludes_benchmarks(monkeypatch):
    import analysis.early_momentum_alternatives as module

    dates = pd.bdate_range("2026-01-01", periods=179)
    frame = pd.DataFrame(index=dates)
    frame["Close"] = 110.0
    frame["SMA200"] = 100.0
    frame["SMA50"] = 105.0
    frame["SMA50_SLOPE"] = 1.0
    frame["Volume"] = 1000.0
    frame["RSI"] = 60.0
    frame["EXT50"] = 4.0
    frame["ACCEL5"] = 2.0
    frame["RET5"] = 3.0
    frame["RET20"] = 8.0
    frame["VOL_RATIO"] = 1.2
    frame["HIGH20_PRIOR"] = 109.0
    frame["BREAK20"] = 1.0
    monkeypatch.setattr(module, "_features", lambda raw: frame.copy())

    candidates = module.build_raw_pipeline_candidates({
        "AAPL": pd.DataFrame(index=dates),
        "SPY": pd.DataFrame(index=dates),
        "^GSPC": pd.DataFrame(index=dates),
    })
    assert set(candidates["Ticker"]) == {"AAPL"}
    assert len(candidates) == 179
    assert candidates["Trading Session"].notna().all()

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
