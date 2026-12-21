import pandas as pd

from analysis.buy_new_momentum_shadow_runtime import _features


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
