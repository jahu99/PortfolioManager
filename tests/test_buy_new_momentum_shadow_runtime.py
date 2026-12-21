import pandas as pd

from analysis.buy_new_momentum_shadow_runtime import (
    _features,
    save_buy_new_momentum_shadow,
)


def test_features_use_adjusted_close_and_raw_dollar_volume():
    index = pd.date_range("2025-01-01", periods=260, freq="B")
    close = pd.Series(range(100, 360), index=index, dtype=float)
    raw = pd.DataFrame({
        "Open": close, "High": close + 2, "Low": close - 2,
        "Close": close, "Adj Close": close * 0.5,
        "Volume": 100_000,
    }, index=index)
    result = _features(raw)
    assert result is not None
    assert result["traded_value"] > 1_000_000
    assert result["momentum"] > 0
    assert result["volatility"] > 0
    assert result["atr_pct"] > 0


def test_features_fail_closed_for_short_history():
    raw = pd.DataFrame({
        "Close": [10.0] * 200, "High": [11.0] * 200,
        "Low": [9.0] * 200, "Volume": [100_000] * 200,
    })
    assert _features(raw) is None



def test_shadow_selection_matches_production_buy_new_count(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    shadow = pd.DataFrame({
        "Ticker": ["A", "B", "C", "OLD"],
        "decision_date": [
            "2026-12-21", "2026-12-21", "2026-12-21", "2026-12-20"
        ],
        "BNM_Shadow_Rank": [1, 2, 3, 1],
        "BNM_Shadow_Selected": [False, False, False, False],
        "BNM_Eligible": [True, True, True, True],
        "Investment Score Pass": [True, True, True, True],
    })
    decisions = pd.DataFrame({
        "Ticker": ["C", "OUTSIDE_SHADOW"],
        "Action": ["BUY NEW", "HOLD"],
    })

    report_path = save_buy_new_momentum_shadow(shadow, decisions)
    report = pd.read_csv(report_path).set_index("Ticker")

    assert report["Production BUY NEW"].sum() == 1
    assert report["BNM_Selection_Target"].eq(1).all()
    assert report.loc["A", "BNM_Shadow_Selected"]
    assert not report.loc["B", "BNM_Shadow_Selected"]
    assert not report.loc["C", "BNM_Shadow_Selected"]
    assert not report.loc["OLD", "BNM_Shadow_Selected"]
