import pandas as pd
from openpyxl import load_workbook

from reports.excel_report import write_buy_new_snapshot_sheets


def test_buy_new_snapshot_sheets_reuse_exact_csv_snapshots(tmp_path):
    scan = pd.DataFrame(
        {
            "Full Scan Rank": range(1, 206),
            "Full Scan Source Row": range(205),
            "Ticker": [f"TICKER{i:03d}" for i in range(205)],
            "Investment Score": [100 - i / 10 for i in range(205)],
            "Snapshot Captured At UTC": ["2026-12-11T09:00:00+00:00"] * 205,
        }
    )
    portfolio = pd.DataFrame(
        {
            "Ticker": ["HELD"],
            "Current Value": [1234.5],
            "Snapshot Captured At UTC": ["2026-12-11T09:00:00+00:00"],
        }
    )
    selector_output = pd.DataFrame(
        {
            "Ticker": ["TICKER204", "TICKER002"],
            "Selected": [True, True],
            "Investment Score": [79.6, 99.8],
            "Snapshot Captured At UTC": ["2026-12-11T09:00:00+00:00"] * 2,
        }
    )

    frames = {
        "full_scan_pool": scan,
        "portfolio_at_selection": portfolio,
        "selector_output": selector_output,
    }
    paths = {}
    for key, frame in frames.items():
        path = tmp_path / f"{key}.csv"
        frame.to_csv(path, index=False)
        paths[key] = path

    workbook_path = tmp_path / "diagnostic.xlsx"
    with pd.ExcelWriter(workbook_path, engine="openpyxl") as writer:
        pd.DataFrame({"Existing": ["unchanged"]}).to_excel(
            writer, sheet_name="Existing Summary", index=False
        )
        write_buy_new_snapshot_sheets(writer, paths)

    workbook = load_workbook(workbook_path, read_only=True, data_only=True)
    assert workbook.sheetnames == [
        "Existing Summary",
        "BUY NEW Full Scan Pool",
        "BUY NEW Portfolio at Selection",
        "BUY NEW Selector Output",
    ]

    full_pool = pd.read_excel(workbook_path, sheet_name="BUY NEW Full Scan Pool")
    pd.testing.assert_frame_equal(full_pool, scan, check_dtype=False)
    assert len(full_pool) == 205
    assert full_pool["Ticker"].iloc[-1] == "TICKER204"
    assert full_pool["Full Scan Rank"].iloc[-1] == 205

    selection_input = pd.read_excel(
        workbook_path, sheet_name="BUY NEW Portfolio at Selection"
    )
    pd.testing.assert_frame_equal(
        selection_input,
        portfolio,
        check_dtype=False,
    )

    selected = pd.read_excel(
        workbook_path, sheet_name="BUY NEW Selector Output"
    )
    pd.testing.assert_frame_equal(
        selected,
        selector_output,
        check_dtype=False,
    )

    assert workbook["Existing Summary"]["A2"].value == "unchanged"
    workbook.close()


def test_buy_new_snapshot_sheet_failure_is_non_fatal(tmp_path, capsys):
    paths = {
        "full_scan_pool": tmp_path / "missing.csv",
        "portfolio_at_selection": tmp_path / "missing-portfolio.csv",
        "selector_output": tmp_path / "missing-output.csv",
    }
    workbook_path = tmp_path / "diagnostic.xlsx"
    with pd.ExcelWriter(workbook_path, engine="openpyxl") as writer:
        pd.DataFrame({"Existing": ["still written"]}).to_excel(
            writer, sheet_name="Existing Summary", index=False
        )
        write_buy_new_snapshot_sheets(writer, paths)

    captured = capsys.readouterr()
    assert "BUY NEW workbook sheet warning" in captured.out
    assert workbook_path.exists()
