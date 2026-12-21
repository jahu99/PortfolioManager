from datetime import date, timedelta

import pandas as pd

from analysis.buy_new_repeat_cap import (
    begin_signal_date,
    filter_recently_selected_candidates,
    get_repeat_cap_excluded_tickers,
    record_final_buy_new_decisions,
)


def signal_day(offset):
    return (date(2026, 1, 1) + timedelta(days=offset)).isoformat()


def test_ticker_expires_after_26_distinct_signal_dates(tmp_path):
    history = tmp_path / "history.json"
    first = signal_day(0)

    begin_signal_date(first, history)
    decisions = pd.DataFrame([
        {"Ticker": "AAA", "Final Action": "BUY NEW"},
    ])
    assert record_final_buy_new_decisions(
        decisions, first, history
    ) == 1

    # 25 subsequent distinct signal dates: still excluded.
    for offset in range(1, 26):
        begin_signal_date(signal_day(offset), history)

    assert "AAA" in get_repeat_cap_excluded_tickers(
        signal_day(25), history
    )

    # The 26th subsequent distinct date: eligible again.
    assert "AAA" not in get_repeat_cap_excluded_tickers(
        signal_day(26), history
    )


def test_duplicate_runs_on_same_date_count_once(tmp_path):
    history = tmp_path / "history.json"
    begin_signal_date(signal_day(0), history)
    begin_signal_date(signal_day(0), history)
    begin_signal_date(signal_day(1), history)

    import json
    state = json.loads(history.read_text())
    assert state["signal_dates"] == [signal_day(0), signal_day(1)]


def test_shortlist_does_not_consume_cap_without_final_buy_new(tmp_path):
    history = tmp_path / "history.json"
    begin_signal_date(signal_day(0), history)

    rejected = pd.DataFrame([
        {"Ticker": "AAA", "Proposed Action": "BUY NEW", "Final Action": "HOLD"},
        {"Ticker": "BBB", "Proposed Action": "BUY NEW", "Final Action": "REJECT"},
    ])
    assert record_final_buy_new_decisions(
        rejected, signal_day(0), history
    ) == 0

    candidates = pd.DataFrame({"Ticker": ["AAA", "BBB", "CCC"]})
    filtered = filter_recently_selected_candidates(
        candidates, signal_day(0), history
    )
    assert filtered["Ticker"].tolist() == ["AAA", "BBB", "CCC"]


def test_repeat_cap_filter_runs_before_top_n_boundary(tmp_path):
    history = tmp_path / "history.json"
    first = signal_day(0)
    begin_signal_date(first, history)
    record_final_buy_new_decisions(
        pd.DataFrame([{"Ticker": "AAA", "Final Action": "BUY NEW"}]),
        first,
        history,
    )

    ranked = pd.DataFrame({
        "Ticker": ["AAA", "BBB", "CCC"],
        "BUY NEW Priority Rank": [1, 2, 3],
    })
    filtered = filter_recently_selected_candidates(
        ranked, signal_day(1), history
    )

    # top_n=2 after filtering gives BBB and CCC, not just BBB.
    assert filtered.head(2)["Ticker"].tolist() == ["BBB", "CCC"]


def test_final_buy_new_recording_is_idempotent_per_ticker_date(tmp_path):
    history = tmp_path / "history.json"
    decisions = pd.DataFrame([
        {"Ticker": "aaa", "Final Action": "BUY NEW"},
        {"Ticker": "AAA", "Final Action": "BUY NEW"},
        {"Ticker": "BBB", "Final Action": "HOLD"},
    ])

    assert record_final_buy_new_decisions(
        decisions, signal_day(0), history
    ) == 1
    assert record_final_buy_new_decisions(
        decisions, signal_day(0), history
    ) == 0

    import json
    state = json.loads(history.read_text())
    assert len(state["selections"]) == 1
    assert state["selections"][0]["ticker"] == "AAA"
