from analysis.buy_new_qualification_age_shadow import (
    record_buy_new_shadow_capture,
)


def _candidate(
    ticker,
    regime=0,
    priority_rank=1,
    score=85,
    production_member=False,
):
    return {
        "Ticker": ticker,
        "_BUY NEW Regime": regime,
        "BUY NEW Priority Rank": priority_rank,
        "Investment Score": score,
        "Technical Score": 80,
        "Quality Score": 75,
        "Growth Score": 70,
        "Confidence Score": 80,
        "Evidence Score": 85,
        "Entry Quality": "REASONABLE",
        "Valuation": "UNKNOWN",
        "Price": 100.0,
        "Price Raw": 100.123,
        "Price Date": "2026-12-22",
        "Signal": "BUY",
        "Production Shortlist Member": production_member,
    }


def _rows(database_path, capture_run_id):
    import sqlite3

    with sqlite3.connect(database_path) as conn:
        return conn.execute(
            """
            SELECT ticker, qualification_start_date, qualification_age_runs,
                   priority_regime, shadow_rank, shadow_selected,
                   baseline_selected, baseline_slot_position, price, price_date
            FROM buy_new_shadow_candidates
            WHERE capture_run_id = ?
            ORDER BY shadow_rank
            """,
            (capture_run_id,),
        ).fetchall()


def test_age_increments_and_shadow_ranks_within_regime(tmp_path):
    database_path = tmp_path / "shadow.db"

    first = record_buy_new_shadow_capture(
        signal_date="2026-12-22",
        candidates=[
            _candidate("AAA", regime=0, priority_rank=2),
            _candidate("BBB", regime=0, priority_rank=1),
            _candidate("CCC", regime=1, priority_rank=1),
        ],
        baseline_selected_tickers={"AAA"},
        baseline_slot_positions={"AAA": 1},
        database_path=database_path,
    )
    assert first["candidate_count"] == 3
    assert first["baseline_selected_count"] == 1

    second = record_buy_new_shadow_capture(
        signal_date="2026-12-23",
        candidates=[
            _candidate(
                "AAA", regime=0, priority_rank=2, production_member=True
            ),
            _candidate(
                "BBB", regime=0, priority_rank=1, production_member=True
            ),
            _candidate("CCC", regime=1, priority_rank=1),
            _candidate("DDD", regime=0, priority_rank=1),
        ],
        baseline_selected_tickers={"BBB", "CCC"},
        baseline_slot_positions={"BBB": 1, "CCC": 2},
        input_candidate_count=20,
        production_shortlist_count=15,
        database_path=database_path,
    )

    assert second["candidate_count"] == 4
    assert second["input_candidate_count"] == 20
    assert second["production_shortlist_count"] == 15
    assert second["shadow_only_governed_count"] == 2

    rows = _rows(database_path, second["capture_run_id"])
    by_ticker = {row[0]: row for row in rows}

    assert by_ticker["AAA"][2] == 2
    assert by_ticker["BBB"][2] == 2
    assert by_ticker["CCC"][2] == 2
    assert by_ticker["DDD"][2] == 1

    # A6 regime 0 stays ahead of regime 1. Within regime 0,
    # qualification age is primary and existing rank breaks ties.
    assert [row[0] for row in rows] == ["BBB", "AAA", "DDD", "CCC"]
    assert by_ticker["BBB"][5] == 1
    assert by_ticker["AAA"][6] == 0
    assert by_ticker["BBB"][6] == 1
    assert by_ticker["BBB"][7] == 1
    assert by_ticker["BBB"][8] == 100.123
    assert by_ticker["BBB"][9] == "2026-12-22"


def test_absence_resets_continuous_qualification_age(tmp_path):
    database_path = tmp_path / "shadow.db"

    record_buy_new_shadow_capture(
        signal_date="2026-12-22",
        candidates=[_candidate("AAA")],
        database_path=database_path,
    )
    empty = record_buy_new_shadow_capture(
        signal_date="2026-12-23",
        candidates=[],
        database_path=database_path,
    )
    assert empty["candidate_count"] == 0

    returned = record_buy_new_shadow_capture(
        signal_date="2026-12-24",
        candidates=[_candidate("AAA")],
        database_path=database_path,
    )
    row = _rows(database_path, returned["capture_run_id"])[0]
    assert row[1] == "2026-12-24"
    assert row[2] == 1


def test_incomplete_capture_breaks_age_continuity(tmp_path):
    database_path = tmp_path / "shadow.db"

    record_buy_new_shadow_capture(
        signal_date="2026-12-22",
        candidates=[_candidate("AAA")],
        database_path=database_path,
    )
    incomplete = record_buy_new_shadow_capture(
        signal_date="2026-12-23",
        candidates=None,
        capture_status="INCOMPLETE",
        database_path=database_path,
    )
    assert incomplete["capture_status"] == "INCOMPLETE"
    assert incomplete["candidate_count"] == 0

    next_run = record_buy_new_shadow_capture(
        signal_date="2026-12-24",
        candidates=[_candidate("AAA")],
        database_path=database_path,
    )
    row = _rows(database_path, next_run["capture_run_id"])[0]
    assert row[1] == "2026-12-24"
    assert row[2] == 1


def test_same_signal_date_rerun_does_not_increment_age(tmp_path):
    database_path = tmp_path / "shadow.db"

    first = record_buy_new_shadow_capture(
        signal_date="2026-12-22",
        candidates=[_candidate("AAA")],
        database_path=database_path,
    )
    same_day = record_buy_new_shadow_capture(
        signal_date="2026-12-22",
        candidates=[_candidate("AAA")],
        database_path=database_path,
    )

    first_row = _rows(database_path, first["capture_run_id"])[0]
    same_day_row = _rows(database_path, same_day["capture_run_id"])[0]
    assert first_row[2] == same_day_row[2] == 1


def test_duplicate_tickers_are_rejected_without_partial_capture(tmp_path):
    database_path = tmp_path / "shadow.db"

    try:
        record_buy_new_shadow_capture(
            signal_date="2026-12-22",
            candidates=[_candidate("AAA"), _candidate(" aaa ")],
            database_path=database_path,
        )
    except ValueError as exc:
        assert "Duplicate ticker" in str(exc)
    else:
        raise AssertionError("Duplicate candidate tickers should be rejected")

    assert not database_path.exists()
