from pathlib import Path

import pandas as pd

from analysis import candidate_ranking_snapshot as snapshot


def test_full_scan_pool_is_deep_copied_before_top_200_truncation():
    results = [
        {
            "Ticker": f"TICKER{i:03d}",
            "Metrics": {"scores": [float(i), float(i + 1)]},
        }
        for i in range(205)
    ]

    full_scan_pool, top_200 = snapshot.capture_buy_new_selection_pool(
        results,
        top_n=200,
    )

    assert len(full_scan_pool) == 205
    assert len(top_200) == 200
    assert full_scan_pool[0]["Ticker"] == "TICKER000"
    assert full_scan_pool[-1]["Ticker"] == "TICKER204"
    assert top_200[0]["Ticker"] == "TICKER000"
    assert top_200[-1]["Ticker"] == "TICKER199"

    # Downstream mutation of a selected row must not alter the audit pool.
    top_200[0]["Metrics"]["scores"][0] = -999.0
    results[204]["Metrics"]["scores"][0] = -888.0

    assert full_scan_pool[0]["Metrics"]["scores"][0] == 0.0
    assert full_scan_pool[-1]["Metrics"]["scores"][0] == 204.0


def test_snapshot_preserves_full_pool_and_inputs(tmp_path, monkeypatch):
    monkeypatch.setattr(snapshot, "DATA_DIRECTORY", tmp_path)

    scan = pd.DataFrame(
        {"Ticker": ["AAA", "BBB", "CCC"], "Score": [90, 80, 70]}
    )
    portfolio = pd.DataFrame({"Holding": ["XYZ"], "Weight": [0.25]})
    selected = pd.DataFrame({"Ticker": ["AAA"], "Selected": [True]})

    scan_before = scan.copy(deep=True)
    portfolio_before = portfolio.copy(deep=True)
    selected_before = selected.copy(deep=True)

    paths = snapshot.save_buy_new_selection_input_snapshot(
        scan, portfolio, selected
    )

    assert set(paths) == {
        "full_scan_pool",
        "portfolio_at_selection",
        "selector_output",
    }
    assert all(Path(path).exists() for path in paths.values())

    saved_scan = pd.read_csv(paths["full_scan_pool"])
    assert saved_scan["Ticker"].tolist() == ["AAA", "BBB", "CCC"]
    assert saved_scan["Full Scan Rank"].tolist() == [1, 2, 3]
    assert saved_scan["Full Scan Source Row"].tolist() == [0, 1, 2]

    saved_portfolio = pd.read_csv(paths["portfolio_at_selection"])
    saved_selected = pd.read_csv(paths["selector_output"])

    timestamps = {
        saved_scan["Snapshot Captured At UTC"].iloc[0],
        saved_portfolio["Snapshot Captured At UTC"].iloc[0],
        saved_selected["Snapshot Captured At UTC"].iloc[0],
    }
    assert len(timestamps) == 1

    pd.testing.assert_frame_equal(scan, scan_before)
    pd.testing.assert_frame_equal(portfolio, portfolio_before)
    pd.testing.assert_frame_equal(selected, selected_before)


def test_snapshot_empty_inputs_still_have_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(snapshot, "DATA_DIRECTORY", tmp_path)

    paths = snapshot.save_buy_new_selection_input_snapshot(
        [], pd.DataFrame(), None
    )

    for path in paths.values():
        saved = pd.read_csv(path)
        assert "Snapshot Captured At UTC" in saved.columns
        assert saved.empty


def test_snapshots_created_in_same_second_do_not_overwrite(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(snapshot, "DATA_DIRECTORY", tmp_path)

    class FixedDateTime:
        calls = 0

        @classmethod
        def now(cls, tz=None):
            from datetime import datetime, timezone

            cls.calls += 1
            return datetime(
                2026, 12, 5, 12, 0, 0,
                cls.calls,
                tzinfo=timezone.utc,
            )

    monkeypatch.setattr(snapshot, "datetime", FixedDateTime)

    first = snapshot.save_buy_new_selection_input_snapshot(
        [{"Ticker": "AAA"}], [], []
    )
    second = snapshot.save_buy_new_selection_input_snapshot(
        [{"Ticker": "BBB"}], [], []
    )

    assert first["full_scan_pool"] != second["full_scan_pool"]
    assert pd.read_csv(first["full_scan_pool"])["Ticker"].tolist() == ["AAA"]
    assert pd.read_csv(second["full_scan_pool"])["Ticker"].tolist() == ["BBB"]
