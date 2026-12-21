"""Unit tests for the BUY NEW momentum shadow selector."""

import pandas as pd
import pytest

from analysis.buy_new_momentum_shadow import rank_buy_new_momentum_shadow


def _candidates():
    return pd.DataFrame(
        [
            {
                "decision_date": "2026-12-01",
                "ticker": "AAA",
                "traded_value": 2_000_000,
                "atr_pct": 3.0,
                "above200": True,
                "trend": True,
                "momentum": 0.30,
                "volatility": 0.20,
            },
            {
                "decision_date": "2026-12-01",
                "ticker": "BBB",
                "traded_value": 2_000_000,
                "atr_pct": 4.0,
                "above200": True,
                "trend": True,
                "momentum": 0.20,
                "volatility": 0.10,
            },
            {
                "decision_date": "2026-12-01",
                "ticker": "CCC",
                "traded_value": 2_000_000,
                "atr_pct": 4.0,
                "above200": True,
                "trend": True,
                "momentum": 0.10,
                "volatility": 0.10,
            },
        ]
    )


def test_eligible_candidates_receive_combined_percentile_score():
    result = rank_buy_new_momentum_shadow(_candidates())

    assert result["BNM_Eligible"].all()
    assert result["BNM_Combined_Score"].notna().all()
    assert result.loc[result["ticker"] == "AAA", "BNM_Shadow_Rank"].item() == 2
    assert result.loc[result["ticker"] == "BBB", "BNM_Shadow_Rank"].item() == 1
    assert result.loc[result["ticker"] == "CCC", "BNM_Shadow_Rank"].item() == 3


def test_each_eligibility_filter_is_applied_and_explained():
    candidates = _candidates()
    candidates.loc[0, "traded_value"] = 999_999
    candidates.loc[1, "atr_pct"] = 5.01
    candidates.loc[2, "above200"] = False

    result = rank_buy_new_momentum_shadow(candidates)

    assert not result["BNM_Eligible"].any()
    assert "LIQUIDITY_BELOW_MINIMUM" in result.loc[0, "BNM_Eligibility_Reason"]
    assert "ATR_ABOVE_MAXIMUM" in result.loc[1, "BNM_Eligibility_Reason"]
    assert "PRICE_NOT_ABOVE_SMA200" in result.loc[2, "BNM_Eligibility_Reason"]


def test_missing_eligibility_data_fails_closed():
    candidates = _candidates()
    candidates.loc[0, "momentum"] = None
    candidates.loc[1, "trend"] = None
    candidates.loc[2, "traded_value"] = None

    result = rank_buy_new_momentum_shadow(candidates)

    assert not result["BNM_Eligible"].any()
    assert result["BNM_Eligibility_Reason"].str.contains("MISSING").any()


def test_missing_volatility_is_eligible_but_not_ranked_or_selected():
    candidates = _candidates()
    candidates.loc[0, "volatility"] = None

    result = rank_buy_new_momentum_shadow(candidates)

    row = result.loc[result["ticker"] == "AAA"].iloc[0]
    assert row["BNM_Eligible"]
    assert row["BNM_Ranking_Status"] == "MISSING_OR_NON_POSITIVE_VOLATILITY"
    assert pd.isna(row["BNM_Shadow_Rank"])
    assert not row["BNM_Shadow_Selected"]


def test_percentile_ranks_are_calculated_separately_per_decision_date():
    candidates = _candidates()
    next_day = candidates.copy()
    next_day["decision_date"] = "2026-12-02"
    next_day["ticker"] = ["DDD", "EEE", "FFF"]
    next_day["momentum"] = [0.03, 0.02, 0.01]
    combined = pd.concat([candidates, next_day], ignore_index=True)

    result = rank_buy_new_momentum_shadow(combined)

    day_one = result[result["decision_date"] == "2026-12-01"]
    day_two = result[result["decision_date"] == "2026-12-02"]

    assert day_one["BNM_Momentum_Rank"].max() == 1.0
    assert day_two["BNM_Momentum_Rank"].max() == 1.0
    assert day_one["BNM_Momentum_Rank"].min() == pytest.approx(1 / 3)
    assert day_two["BNM_Momentum_Rank"].min() == pytest.approx(1 / 3)


def test_daily_capacity_is_applied_per_date():
    candidates = _candidates()
    next_day = candidates.copy()
    next_day["decision_date"] = "2026-12-02"
    next_day["ticker"] = ["DDD", "EEE", "FFF"]
    combined = pd.concat([candidates, next_day], ignore_index=True)

    result = rank_buy_new_momentum_shadow(combined, max_selections=2)

    assert result.groupby("decision_date")["BNM_Shadow_Selected"].sum().to_dict() == {
        "2026-12-01": 2,
        "2026-12-02": 2,
    }


def test_date_specific_capacity_and_stable_ticker_tiebreak():
    candidates = _candidates()
    candidates["momentum"] = 0.10
    candidates["volatility"] = 0.10

    result = rank_buy_new_momentum_shadow(
        candidates,
        max_selections={"2026-12-01": 1},
    )

    selected = result.loc[result["BNM_Shadow_Selected"], "ticker"].tolist()
    assert selected == ["AAA"]


def test_required_columns_are_enforced():
    with pytest.raises(ValueError, match="Missing required"):
        rank_buy_new_momentum_shadow(pd.DataFrame({"ticker": ["AAA"]}))


def test_invalid_daily_capacity_is_rejected():
    with pytest.raises(ValueError, match="non-negative integers"):
        rank_buy_new_momentum_shadow(_candidates(), max_selections=-1)
