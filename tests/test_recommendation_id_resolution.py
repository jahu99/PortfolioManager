import sqlite3

from data import database


def _connection_with_recommendations(rows):
    connection = sqlite3.connect(":memory:")
    connection.execute(
        """
        CREATE TABLE recommendations (
            id INTEGER PRIMARY KEY,
            date TEXT,
            ticker TEXT
        )
        """
    )
    connection.executemany(
        "INSERT INTO recommendations (id, date, ticker) VALUES (?, ?, ?)",
        rows,
    )
    return connection


def test_resolves_explicit_id_for_matching_ticker(monkeypatch):
    connection = _connection_with_recommendations([
        (101, "2026-10-07", "INOD"),
    ])
    monkeypatch.setattr(database, "get_connection", lambda: connection)

    assert database.resolve_candidate_recommendation_id(
        ticker="INOD",
        recommendation_id=101,
    ) == 101


def test_rejects_explicit_id_for_different_ticker(monkeypatch):
    connection = _connection_with_recommendations([
        (101, "2026-10-07", "INOD"),
        (102, "2026-10-07", "AAPL"),
    ])
    monkeypatch.setattr(database, "get_connection", lambda: connection)

    # An invalid explicit ID must not fall back to the date match.
    assert database.resolve_candidate_recommendation_id(
        ticker="AAPL",
        recommendation_id=101,
        recommendation_date="2026-10-07",
    ) is None


def test_resolves_unique_ticker_date_match(monkeypatch):
    connection = _connection_with_recommendations([
        (101, "2026-10-07", "INOD"),
        (102, "2026-10-08", "INOD"),
    ])
    monkeypatch.setattr(database, "get_connection", lambda: connection)

    assert database.resolve_candidate_recommendation_id(
        ticker="INOD",
        recommendation_date="2026-10-07",
    ) == 101


def test_rejects_ambiguous_ticker_date_match(monkeypatch):
    connection = _connection_with_recommendations([
        (101, "2026-10-07", "INOD"),
        (102, "2026-10-07", "INOD"),
    ])
    monkeypatch.setattr(database, "get_connection", lambda: connection)

    assert database.resolve_candidate_recommendation_id(
        ticker="INOD",
        recommendation_date="2026-10-07",
    ) is None


def test_returns_none_when_no_match(monkeypatch):
    connection = _connection_with_recommendations([
        (101, "2026-10-07", "INOD"),
    ])
    monkeypatch.setattr(database, "get_connection", lambda: connection)

    assert database.resolve_candidate_recommendation_id(
        ticker="INOD",
        recommendation_date="2026-10-08",
    ) is None


def test_accepts_explicit_integer_string_id(monkeypatch):
    connection = _connection_with_recommendations([
        (101, "2026-10-07", "INOD"),
    ])
    monkeypatch.setattr(database, "get_connection", lambda: connection)
    assert database.resolve_candidate_recommendation_id(
        ticker="INOD",
        recommendation_id="101",
    ) == 101


def test_rejects_boolean_recommendation_id(monkeypatch):
    connection = _connection_with_recommendations([
        (1, "2026-10-07", "INOD"),
    ])
    monkeypatch.setattr(database, "get_connection", lambda: connection)
    assert database.resolve_candidate_recommendation_id(
        ticker="INOD",
        recommendation_id=True,
    ) is None


def test_rejects_fractional_recommendation_id(monkeypatch):
    connection = _connection_with_recommendations([
        (101, "2026-10-07", "INOD"),
    ])
    monkeypatch.setattr(database, "get_connection", lambda: connection)
    assert database.resolve_candidate_recommendation_id(
        ticker="INOD",
        recommendation_id=101.5,
    ) is None


def test_final_result_does_not_restore_unvalidated_base_row_id():
    from analysis.final_portfolio_decision import build_final_result

    base_row = {
        "Ticker": "INOD",
        "Recommendation ID": 999,
        "Asset Type": "STOCK",
        "Signal": "HOLD",
        "Investment Score": 80,
    }

    chain = {
        "candidate": {
            "ticker": "INOD",
            "asset_type": "STOCK",
            "analysis": {},
            "ownership": {},
        },
        "deterministic": {},
        "explanation": {},
        "review": {},
        "reconciliation": {},
    }

    result = build_final_result(
        base_row=base_row,
        chain=chain,
    )

    assert result["Recommendation ID"] is None
