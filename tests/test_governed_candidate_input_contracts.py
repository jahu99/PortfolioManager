"""Regression tests for recommendation evidence identity and action normalisation."""

from agents import ai_decision_context
from agents.ai_decision_layer import normalise_decision_action


def test_generic_buy_is_normalised_using_authoritative_ownership():
    assert normalise_decision_action("BUY", existing_holding=False) == "BUY NEW"
    assert normalise_decision_action("BUY", existing_holding=True) == "BUY MORE"


def test_watch_is_normalised_to_non_trading_hold():
    assert normalise_decision_action("WATCH", existing_holding=False) == "HOLD"
    assert normalise_decision_action("WATCH", existing_holding=True) == "HOLD"


def test_canonical_actions_are_preserved():
    assert normalise_decision_action("BUY NEW", existing_holding=False) == "BUY NEW"
    assert normalise_decision_action("SELL", existing_holding=True) == "SELL"


def test_evidence_snapshot_requires_matching_ticker_and_id(monkeypatch):
    evidence = {"recommendation_id": 41, "ticker": "KBR", "risk_score": 0}
    monkeypatch.setattr(
        ai_decision_context,
        "get_recommendation_evidence",
        lambda recommendation_id: evidence,
    )
    result = ai_decision_context.get_recommendation_evidence_snapshot(
        {"Ticker": "KBR", "Recommendation ID": 41}
    )
    assert result == evidence


def test_evidence_snapshot_rejects_ticker_mismatch(monkeypatch):
    monkeypatch.setattr(
        ai_decision_context,
        "get_recommendation_evidence",
        lambda recommendation_id: {
            "recommendation_id": 41, "ticker": "YALA", "risk_score": 0
        },
    )
    result = ai_decision_context.get_recommendation_evidence_snapshot(
        {"Ticker": "KBR", "Recommendation ID": 41}
    )
    assert result == {}


def test_evidence_snapshot_rejects_id_mismatch(monkeypatch):
    monkeypatch.setattr(
        ai_decision_context,
        "get_recommendation_evidence",
        lambda recommendation_id: {
            "recommendation_id": 42, "ticker": "KBR", "risk_score": 0
        },
    )
    result = ai_decision_context.get_recommendation_evidence_snapshot(
        {"Ticker": "KBR", "Recommendation ID": 41}
    )
    assert result == {}


def test_current_candidate_value_takes_precedence_over_snapshot():
    result = ai_decision_context.merge_evidence_value(
        {"Risk Score": 10},
        {"risk_score": 35},
        "Risk Score",
        evidence_key="risk_score",
        default=0,
    )
    assert result == 10


def test_snapshot_value_is_fallback_when_candidate_value_missing():
    result = ai_decision_context.merge_evidence_value(
        {},
        {"risk_score": 35},
        "Risk Score",
        evidence_key="risk_score",
        default=0,
    )
    assert result == 35


def test_default_is_used_when_candidate_and_snapshot_values_missing():
    result = ai_decision_context.merge_evidence_value(
        {},
        {},
        "Risk Score",
        evidence_key="risk_score",
        default=0,
    )
    assert result == 0


def test_zero_candidate_value_is_preserved():
    result = ai_decision_context.merge_evidence_value(
        {"Risk Score": 0},
        {"risk_score": 35},
        "Risk Score",
        evidence_key="risk_score",
        default=10,
    )
    assert result == 0
