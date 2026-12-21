import ast
from pathlib import Path

import pandas as pd

from analysis import buy_new_momentum_shadow_runtime as shadow_runtime
from analysis import scanner


def _price_history():
    index = pd.date_range("2025-01-01", periods=260, freq="B")
    close = pd.Series(range(50, 310), index=index, dtype=float)
    return pd.DataFrame(
        {
            "Open": close,
            "High": close + 2,
            "Low": close - 2,
            "Close": close,
            "Adj Close": close,
            "Volume": 500_000,
        },
        index=index,
    )


def test_full_scanner_output_preserves_production_top_200_and_feeds_shadow(
    tmp_path, monkeypatch
):
    tickers = [f"T{i:03d}" for i in range(205)]
    history = _price_history()

    monkeypatch.setattr(
        scanner,
        "get_stock_data",
        lambda ticker, period: history.copy(),
    )

    def add_test_indicators(frame):
        frame = frame.copy()
        frame["SMA50"] = frame["Close"].rolling(50).mean()
        frame["SMA200"] = frame["Close"].rolling(200).mean()
        frame["RSI"] = 60.0
        frame["MACD"] = 1.0
        frame["MACD_signal"] = 0.5
        frame["Return_3m"] = 0.1
        frame["Volume_avg"] = frame["Volume"].rolling(20).mean()
        return frame

    monkeypatch.setattr(scanner, "add_indicators", add_test_indicators)
    monkeypatch.setattr(
        scanner,
        "score_stock",
        lambda frame: {
            "Technical Score": float(1000 - int(frame.index[-1].day)),
            "Technical Reasons": [],
            "Technical Risks": [],
        },
    )

    # Deterministic unique scores: ticker order is controlled independently
    # of the market-data frame.
    score_by_ticker = {
        ticker: float(1000 - i)
        for i, ticker in enumerate(tickers)
    }
    monkeypatch.setattr(
        scanner,
        "score_stock",
        lambda frame: {"Technical Score": 1.0},
    )

    # Use the actual ticker to produce a unique, deterministic score.
    original_get_stock_data = scanner.get_stock_data

    def scored_data(ticker, period):
        frame = original_get_stock_data(ticker, period)
        frame.attrs["test_ticker"] = ticker
        return frame

    monkeypatch.setattr(scanner, "get_stock_data", scored_data)

    def deterministic_score(frame):
        ticker = frame.attrs.get("test_ticker")
        return {"Technical Score": score_by_ticker[ticker]}

    monkeypatch.setattr(scanner, "score_stock", deterministic_score)

    all_candidates = scanner.run_market_scan(
        tickers,
        limit=200,
        return_all=True,
    )
    production_candidates = all_candidates[:200]

    # The default scanner contract remains unchanged.
    default_candidates = scanner.run_market_scan(tickers, limit=200)

    expected_order = sorted(
        tickers,
        key=lambda ticker: score_by_ticker[ticker],
        reverse=True,
    )

    assert len(all_candidates) == 205
    assert [item["Ticker"] for item in all_candidates] == expected_order
    assert len(production_candidates) == 200
    assert [item["Ticker"] for item in production_candidates] == expected_order[:200]
    assert [item["Ticker"] for item in default_candidates] == expected_order[:200]
    assert all("Raw df" in item for item in all_candidates)

    # Run the real shadow evaluator over all 205 scanner candidates.
    monkeypatch.setattr(
        shadow_runtime,
        "get_fundamentals",
        lambda ticker: {},
    )
    monkeypatch.setattr(
        shadow_runtime,
        "score_quality",
        lambda fundamentals: (70, []),
    )
    monkeypatch.setattr(
        shadow_runtime,
        "score_growth",
        lambda fundamentals: {"Growth Score": 70},
    )

    shadow = shadow_runtime.build_buy_new_momentum_shadow(
        all_candidates,
        {
            "Technical Weight": 0.600,
            "Quality Weight": 0.213,
            "Growth Weight": 0.187,
        },
    )

    assert len(shadow) == 205
    assert shadow["Ticker"].nunique() == 205
    assert shadow["BNM_Eligible"].all()
    assert shadow["Scoring Status"].eq("SCORED_PASS").all()

    # Production decisions deliberately include two tickers outside the
    # shadow's top-ranked selections. The shadow must only annotate them.
    production_decisions = pd.DataFrame(
        {
            "Ticker": ["T000", "T001", "T204"],
            "Action": ["BUY NEW", "HOLD", "BUY NEW"],
        }
    )

    monkeypatch.chdir(tmp_path)
    report_path = shadow_runtime.save_buy_new_momentum_shadow(
        shadow,
        production_decisions,
    )
    report = pd.read_csv(report_path)

    assert len(report) == 205
    assert report["Production BUY NEW"].sum() == 2
    assert report["BNM_Selection_Target"].eq(2).all()
    assert report["BNM_Shadow_Selected"].sum() == 2
    assert report.loc[
        report["Ticker"].eq("T000"), "Production BUY NEW"
    ].item()
    assert report.loc[
        report["Ticker"].eq("T204"), "Production BUY NEW"
    ].item()


def test_main_wires_full_universe_to_shadow_and_top_200_to_production():
    source = (Path(__file__).resolve().parents[1] / "main.py").read_text()
    tree = ast.parse(source)

    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    ]

    scanner_calls = [
        node for node in calls if node.func.id == "run_market_scan"
    ]
    assert len(scanner_calls) == 1
    assert any(
        keyword.arg == "return_all"
        and isinstance(keyword.value, ast.Constant)
        and keyword.value.value is True
        for keyword in scanner_calls[0].keywords
    )

    main_source = source.replace(" ", "").replace("\\n", "")
    assert "candidates=all_candidates[:200]" in main_source

    shadow_calls = [
        node for node in calls
        if node.func.id == "build_buy_new_momentum_shadow"
    ]
    assert len(shadow_calls) == 1
    assert isinstance(shadow_calls[0].args[0], ast.Name)
    assert shadow_calls[0].args[0].id == "all_candidates"

    save_calls = [
        node for node in calls
        if node.func.id == "save_buy_new_momentum_shadow"
    ]
    assert len(save_calls) == 1

    # Persistence must occur after the portfolio-processing exception
    # handler, rather than being skipped when that processing fails.
    assert save_calls[0].lineno > max(
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Name)
            and target.id == "portfolio_manager_review"
            for target in node.targets
        )
    )
