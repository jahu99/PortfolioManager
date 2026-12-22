import pandas as pd
import pytest

from analysis.early_entry_engine import (
    _technical_score_series,
    rank_daily_signals,
)
from analysis.scorer import score_stock
from analysis.buy_new_pipeline_comparison import (
    bootstrap_block_ci,
    build_candidate_characteristic_diagnostics,
    build_scorecard,
    simulate_funded_portfolio,
)


def test_technical_score_reproduces_existing_score_components():
    frame = pd.DataFrame(
        {
            "Close": [110.0, 90.0, 105.0],
            "SMA50": [100.0, 100.0, 100.0],
            "SMA200": [95.0, 100.0, 100.0],
            "RSI": [60.0, 45.0, 75.0],
            "Return_3m": [0.25, -0.02, 0.10],
            "Volume": [160.0, 100.0, 130.0],
            "Volume_avg": [100.0, 100.0, 100.0],
        }
    )

    assert _technical_score_series(frame).tolist() == [100, 2, 68]


def test_daily_ranking_selects_three_and_uses_frozen_tiebreak_order():
    rows = []
    for ticker, improvement, participation, return_5d in [
        ("AAA", 10, 1.2, 4.0),
        ("BBB", 12, 1.1, 3.0),
        ("CCC", 12, 1.3, 2.0),
        ("DDD", 9, 1.5, 1.0),
    ]:
        rows.append(
            {
                "Ticker": ticker,
                "Signal Date": "2026-10-01",
                "Score Improvement 5D": improvement,
                "Volume Participation": participation,
                "Return 5D %": return_5d,
            }
        )

    selected = rank_daily_signals(pd.DataFrame(rows), slots=3)

    assert selected["Ticker"].tolist() == ["CCC", "BBB", "AAA"]
    assert selected["Daily Rank"].tolist() == [1, 2, 3]
    assert selected["Selected"].all()


def test_daily_ranking_keeps_dates_independent():
    frame = pd.DataFrame(
        [
            {"Ticker": "AAA", "Signal Date": "2026-10-01",
             "Score Improvement 5D": 10, "Volume Participation": 1.2,
             "Return 5D %": 2.0},
            {"Ticker": "BBB", "Signal Date": "2026-10-02",
             "Score Improvement 5D": 9, "Volume Participation": 1.1,
             "Return 5D %": 3.0},
        ]
    )

    selected = rank_daily_signals(frame, slots=1)

    assert len(selected) == 2
    assert selected.groupby("Signal Date").size().to_dict() == {
        "2026-10-01": 1,
        "2026-10-02": 1,
    }



def test_vectorised_technical_score_matches_production_scorer():
    frame = pd.DataFrame(
        {
            "Close": [110.0, 90.0, 105.0, 120.0],
            "SMA50": [100.0, 100.0, 100.0, 110.0],
            "SMA200": [95.0, 100.0, 100.0, 115.0],
            "RSI": [60.0, 45.0, 75.0, 72.0],
            "Return_3m": [0.25, -0.02, 0.10, 0.30],
            "Volume": [160.0, 100.0, 130.0, 180.0],
            "Volume_avg": [100.0, 100.0, 100.0, 100.0],
        }
    )
    expected = [score_stock(frame.iloc[[i]])["Technical Score"] for i in range(len(frame))]
    assert _technical_score_series(frame).tolist() == expected


def test_funded_portfolio_uses_next_open_and_fixed_round_trip_cost():
    dates = pd.date_range("2026-01-01", periods=6, freq="B")
    history = pd.DataFrame(
        {
            "Open": [99.0, 100.0, 101.0, 102.0, 103.0, 104.0],
            "High": [100.0, 102.0, 103.0, 104.0, 105.0, 106.0],
            "Low": [98.0, 99.0, 100.0, 101.0, 102.0, 103.0],
            "Close": [99.0, 101.0, 102.0, 103.0, 104.0, 105.0],
            "Volume": [1000000] * 6,
        },
        index=dates,
    )
    events = pd.DataFrame(
        [{"Ticker": "AAA", "Signal Date": "2025-12-31",
          "Entry Date": "2026-01-02", "Entry Open": 100.0, "Daily Rank": 1}]
    )
    result = simulate_funded_portfolio(
        events, {"AAA": history}, horizon=5, slots=3, initial_capital=100000.0
    )
    assert result["trades"] == 1
    assert result["ending_equity"] == pytest.approx(101600.0, abs=0.02)
    assert result["skipped_no_slot"] == 0



def test_block_bootstrap_is_deterministic_and_respects_short_series():
    values = pd.Series([1.0, -1.0, 2.0, -2.0, 3.0, -3.0] * 8)
    first = bootstrap_block_ci(values, seed=7, reps=300, block_length=5)
    second = bootstrap_block_ci(values, seed=7, reps=300, block_length=5)
    assert first == second
    assert first[0] < first[1]
    low, high = bootstrap_block_ci(pd.Series([1.0]))
    assert pd.isna(low) and pd.isna(high)


def test_scorecard_uses_full_trading_calendar_not_only_signal_dates():
    baseline = pd.DataFrame(
        [{"Signal Date": "2026-01-05", "5D Net Return %": 1.0,
          "10D Net Return %": 1.0, "20D Net Return %": 1.0,
          "5D MAE %": -1.0, "10D MAE %": -1.0, "20D MAE %": -1.0}]
    )
    candidate = baseline.copy()
    candidate["5D Net Return %"] = 2.0
    candidate["10D Net Return %"] = 2.0
    candidate["20D Net Return %"] = 2.0
    calendar = pd.bdate_range("2026-01-05", periods=25).strftime("%Y-%m-%d").tolist()
    scorecard, verdict = build_scorecard(
        baseline, candidate, "2026-01-20", calendar
    )
    holdout = scorecard[scorecard["Segment"].eq("HOLDOUT")]
    assert holdout["Trading Sessions"].eq(14).all()
    assert verdict == "INSUFFICIENT EVIDENCE"


def test_characteristic_diagnostics_report_buckets_without_tuning():
    events = pd.DataFrame(
        [{
            "Score Improvement 5D": 12.0,
            "Volume Participation": 1.3,
            "Return 5D %": 3.0,
            "Extension SMA50 %": 4.0,
            "RSI": 55.0,
            "Return 20D %": 4.0,
            "5D Net Return %": 1.0,
            "10D Net Return %": 2.0,
            "20D Net Return %": 3.0,
            "5D MAE %": -1.0,
            "10D MAE %": -2.0,
            "20D MAE %": -3.0,
        }]
    )
    result = build_candidate_characteristic_diagnostics(events)
    assert len(result) == 18
    assert result["Trades"].sum() == 6
    assert result.loc[
        result["Feature"].eq("Score Improvement 5D")
        & result["Bucket"].eq("10–14.99"),
        "5D Mean Net %",
    ].iloc[0] == 1.0
