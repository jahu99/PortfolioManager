"""Persistent rolling signal-date cap for production BUY NEW selection."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import pandas as pd

REPEAT_CAP_SIGNAL_DATES = 26
DEFAULT_HISTORY_PATH = Path("data/buy_new_repeat_cap_history.json")


def _normalise_ticker(value):
    if value is None or pd.isna(value):
        return ""
    return str(value).strip().upper()


def _validate_signal_date(signal_date):
    value = str(signal_date or "").strip()
    if not value:
        raise ValueError("A BUY NEW repeat-cap signal_date is required.")
    # Enforce sortable ISO calendar dates.
    from datetime import date
    parsed = date.fromisoformat(value)
    return parsed.isoformat()


def _load_history(history_path=None):
    path = Path(history_path or DEFAULT_HISTORY_PATH)
    if not path.exists():
        return {
            "version": 1,
            "signal_dates": [],
            "selections": [],
        }

    with path.open("r", encoding="utf-8") as handle:
        state = json.load(handle)

    if not isinstance(state, dict) or state.get("version") != 1:
        raise ValueError(f"Unsupported BUY NEW repeat-cap history: {path}")

    dates = state.get("signal_dates")
    selections = state.get("selections")
    if not isinstance(dates, list) or not isinstance(selections, list):
        raise TypeError(f"Invalid BUY NEW repeat-cap history structure: {path}")

    state["signal_dates"] = sorted({
        _validate_signal_date(value) for value in dates
    })

    for event in selections:
        if not isinstance(event, dict):
            raise TypeError(f"Invalid selection event in {path}")
        event["ticker"] = _normalise_ticker(event.get("ticker"))
        event["signal_date"] = _validate_signal_date(
            event.get("signal_date")
        )
        if not event["ticker"]:
            raise ValueError(f"Missing ticker in selection event in {path}")
        if event["signal_date"] not in state["signal_dates"]:
            state["signal_dates"].append(event["signal_date"])

    state["signal_dates"] = sorted(set(state["signal_dates"]))
    return state


def _save_history(state, history_path=None):
    path = Path(history_path or DEFAULT_HISTORY_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)

    fd, temporary_name = tempfile.mkstemp(
        prefix=path.name + ".",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, path)
    finally:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)


def begin_signal_date(signal_date, history_path=None):
    """Record a distinct pipeline signal date; repeated runs that day count once."""
    signal_date = _validate_signal_date(signal_date)
    state = _load_history(history_path)

    if signal_date not in state["signal_dates"]:
        state["signal_dates"].append(signal_date)
        state["signal_dates"] = sorted(set(state["signal_dates"]))
        _save_history(state, history_path)

    return state


def get_repeat_cap_excluded_tickers(signal_date, history_path=None):
    """Return tickers selected within the preceding 25 signal-date intervals.

    A ticker selected on date index i becomes eligible at index i+26.
    """
    signal_date = _validate_signal_date(signal_date)
    state = begin_signal_date(signal_date, history_path)
    date_positions = {
        value: index for index, value in enumerate(state["signal_dates"])
    }
    current_position = date_positions[signal_date]
    excluded = set()

    for event in state["selections"]:
        selected_position = date_positions[event["signal_date"]]
        elapsed = current_position - selected_position
        if 0 <= elapsed < REPEAT_CAP_SIGNAL_DATES:
            excluded.add(event["ticker"])

    return excluded


def filter_recently_selected_candidates(
    candidates,
    signal_date,
    history_path=None,
):
    """Apply the repeat cap to ranked candidates before the top-N boundary."""
    if candidates is None or candidates.empty:
        return pd.DataFrame() if candidates is None else candidates.copy()

    if "Ticker" not in candidates.columns:
        raise ValueError("BUY NEW candidates must contain a Ticker column.")

    excluded = get_repeat_cap_excluded_tickers(
        signal_date,
        history_path=history_path,
    )
    if not excluded:
        return candidates.copy()

    tickers = candidates["Ticker"].map(_normalise_ticker)
    return candidates.loc[~tickers.isin(excluded)].copy()


def record_final_buy_new_decisions(
    final_decisions,
    signal_date,
    history_path=None,
):
    """Persist only decisions whose final governed action is BUY NEW."""
    signal_date = _validate_signal_date(signal_date)
    state = begin_signal_date(signal_date, history_path)

    if final_decisions is None:
        return 0

    if isinstance(final_decisions, pd.DataFrame):
        frame = final_decisions.copy()
        audit_run_id = final_decisions.attrs.get("audit_run_id")
    else:
        frame = pd.DataFrame(final_decisions)
        audit_run_id = None

    required = {"Ticker", "Final Action"}
    if not required.issubset(frame.columns):
        return 0

    existing_ids = {
        event.get("selection_id")
        for event in state["selections"]
    }
    added = 0

    for row in frame.to_dict(orient="records"):
        ticker = _normalise_ticker(row.get("Ticker"))
        final_action = str(row.get("Final Action", "")).strip().upper()

        if not ticker or final_action != "BUY NEW":
            continue

        selection_id = f"{signal_date}|{ticker}"
        if selection_id in existing_ids:
            continue

        recommendation_id = (
            row.get("recommendation_id")
            or row.get("Recommendation ID")
            or row.get("Recommendation_ID")
        )

        state["selections"].append({
            "selection_id": selection_id,
            "ticker": ticker,
            "signal_date": signal_date,
            "final_action": "BUY NEW",
            "recommendation_id": (
                str(recommendation_id)
                if recommendation_id is not None
                else None
            ),
            "audit_run_id": (
                str(audit_run_id)
                if audit_run_id is not None
                else None
            ),
        })
        existing_ids.add(selection_id)
        added += 1

    if added:
        _save_history(state, history_path)

    return added
