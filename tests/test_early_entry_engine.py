import pandas as pd

from analysis.early_entry_engine import (
    _technical_score_series,
    rank_daily_signals,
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
