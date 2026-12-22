"""Prospective shadow capture for continuous BUY NEW qualification age.

This module is observational only. It stores the complete governed
pre-slot candidate pool and compares the current production selection
with an age-first shadow selection without changing production actions.
"""

from __future__ import annotations

import json
import math
import sqlite3
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable


DEFAULT_DATABASE_PATH = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "portfolio_manager.db"
)
CAPTURE_VERSION = 1
SHADOW_SLOT_LIMIT = 3


def _text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    value = str(value).strip()
    if not value or value.lower() in {"nan", "nat", "none", "<na>"}:
        return default
    return value


def _ticker(value: Any) -> str:
    return _text(value).upper()


def _number(value: Any) -> float | None:
    if value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _integer(value: Any, default: int = 99) -> int:
    number = _number(value)
    return int(number) if number is not None else default


def _date(value: str) -> date:
    try:
        return date.fromisoformat(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError("signal_date must be an ISO YYYY-MM-DD date") from exc


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "item"):
        try:
            return _json_value(value.item())
        except (TypeError, ValueError):
            pass
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_value(item) for item in value]
    return str(value)


def _candidate_payload(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "ticker": _ticker(row.get("Ticker")),
        "signal": _text(row.get("Signal")).upper(),
        "investment_score": _number(row.get("Investment Score")),
        "technical_score": _number(row.get("Technical Score")),
        "quality_score": _number(row.get("Quality Score")),
        "growth_score": _number(row.get("Growth Score")),
        "confidence_score": _number(
            row.get("Confidence Score", row.get("Confidence"))
        ),
        "evidence_score": _number(row.get("Evidence Score")),
        "entry_quality": _text(row.get("Entry Quality"), "UNKNOWN").upper(),
        "valuation": _text(row.get("Valuation"), "UNKNOWN").upper(),
        "price": _number(
            row.get("Price Raw", row.get("Price", row.get("Current Price")))
        ),
        "price_date": _text(
            row.get("Price Date", row.get("Price Date UTC", row.get("Date")))
        ),
        "priority_regime": _integer(
            row.get("_BUY NEW Regime", row.get("BUY NEW Priority Regime"))
        ),
        "priority_rank": _number(row.get("BUY NEW Priority Rank")),
        "investment_score_tier": _number(row.get("Investment Score Tier")),
        "h1": _text(row.get("H1"), "UNKNOWN"),
        "recommendation_id": _text(
            row.get(
                "recommendation_id",
                row.get("Recommendation ID", row.get("Recommendation_ID")),
            )
        ),
        "production_shortlist_member": int(
            _text(row.get("Production Shortlist Member")).upper()
            in {"TRUE", "1", "YES"}
        ),
    }


def _shadow_sort_key(row: dict[str, Any]) -> tuple[Any, ...]:
    return (
        _integer(row.get("priority_regime")),
        -_integer(row.get("qualification_age_runs"), default=0),
        (
            _number(row.get("priority_rank"))
            if _number(row.get("priority_rank")) is not None
            else float("inf")
        ),
        -(
            _number(row.get("investment_score"))
            if _number(row.get("investment_score")) is not None
            else float("-inf")
        ),
        _ticker(row.get("ticker")),
    )


def ensure_shadow_schema(conn: sqlite3.Connection) -> None:
    """Create the versioned shadow-capture tables and indexes."""
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS buy_new_shadow_capture_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            capture_key TEXT NOT NULL UNIQUE,
            audit_run_id INTEGER,
            signal_date TEXT NOT NULL,
            captured_at_utc TEXT NOT NULL,
            capture_status TEXT NOT NULL
                CHECK (capture_status IN ('COMPLETE', 'INCOMPLETE')),
            candidate_count INTEGER NOT NULL DEFAULT 0,
            input_candidate_count INTEGER,
            production_shortlist_count INTEGER,
            shadow_only_governed_count INTEGER NOT NULL DEFAULT 0,
            capture_version INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS buy_new_shadow_candidates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            capture_run_id INTEGER NOT NULL,
            ticker TEXT NOT NULL,
            production_shortlist_member INTEGER NOT NULL DEFAULT 0
                CHECK (production_shortlist_member IN (0, 1)),
            qualification_start_date TEXT NOT NULL,
            qualification_age_runs INTEGER NOT NULL,
            qualification_age_calendar_days INTEGER NOT NULL,
            priority_regime INTEGER NOT NULL,
            priority_rank REAL,
            baseline_selected INTEGER NOT NULL
                CHECK (baseline_selected IN (0, 1)),
            baseline_slot_position INTEGER,
            shadow_rank INTEGER NOT NULL,
            shadow_selected INTEGER NOT NULL
                CHECK (shadow_selected IN (0, 1)),
            investment_score REAL,
            technical_score REAL,
            quality_score REAL,
            growth_score REAL,
            confidence_score REAL,
            evidence_score REAL,
            entry_quality TEXT,
            valuation TEXT,
            price REAL,
            price_date TEXT,
            signal TEXT,
            recommendation_id TEXT,
            candidate_json TEXT NOT NULL,
            UNIQUE (capture_run_id, ticker),
            FOREIGN KEY (capture_run_id)
                REFERENCES buy_new_shadow_capture_runs(id)
                ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_buy_new_shadow_runs_date
            ON buy_new_shadow_capture_runs(signal_date, captured_at_utc);

        CREATE INDEX IF NOT EXISTS idx_buy_new_shadow_candidates_ticker
            ON buy_new_shadow_candidates(ticker, capture_run_id);

        CREATE INDEX IF NOT EXISTS idx_buy_new_shadow_candidates_run_rank
            ON buy_new_shadow_candidates(capture_run_id, shadow_rank);
        """
    )


def record_buy_new_shadow_capture(
    *,
    signal_date: str,
    candidates: Iterable[dict[str, Any]] | None,
    baseline_selected_tickers: Iterable[str] = (),
    baseline_slot_positions: dict[str, int] | None = None,
    audit_run_id: int | None = None,
    capture_status: str = "COMPLETE",
    input_candidate_count: int | None = None,
    production_shortlist_count: int | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    """Persist one complete or explicitly incomplete governed pre-slot pool.

    Qualification age advances once per distinct captured signal date.
    A ticker absent from the immediately preceding complete capture starts
    a new qualification period. An incomplete capture breaks continuity.
    """
    parsed_date = _date(signal_date)
    signal_date = parsed_date.isoformat()
    capture_status = _text(capture_status).upper()
    if capture_status not in {"COMPLETE", "INCOMPLETE"}:
        raise ValueError("capture_status must be COMPLETE or INCOMPLETE")

    baseline_selected = {_ticker(value) for value in baseline_selected_tickers}
    baseline_selected.discard("")
    baseline_slot_positions = {
        _ticker(key): int(value)
        for key, value in (baseline_slot_positions or {}).items()
        if _ticker(key)
    }

    payloads: dict[str, dict[str, Any]] = {}
    if capture_status == "COMPLETE":
        for source_row in candidates or ():
            row = dict(source_row)
            payload = _candidate_payload(row)
            ticker = payload["ticker"]
            if not ticker:
                continue
            if ticker in payloads:
                raise ValueError(
                    f"Duplicate ticker in governed BUY NEW shadow pool: {ticker}"
                )
            payloads[ticker] = payload

    db_path = Path(database_path or DEFAULT_DATABASE_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    captured_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    capture_key = uuid.uuid4().hex

    conn = sqlite3.connect(str(db_path))
    try:
        ensure_shadow_schema(conn)

        previous_state: dict[str, tuple[str, int]] = {}
        previous = conn.execute(
            """
            SELECT id, signal_date, capture_status
            FROM buy_new_shadow_capture_runs
            WHERE signal_date <= ?
            ORDER BY signal_date DESC, captured_at_utc DESC, id DESC
            LIMIT 1
            """,
            (signal_date,),
        ).fetchone()

        same_signal_date = bool(
            previous and previous[1] == signal_date
        )
        if previous and previous[2] == "COMPLETE":
            previous_rows = conn.execute(
                """
                SELECT ticker, qualification_start_date, qualification_age_runs
                FROM buy_new_shadow_candidates
                WHERE capture_run_id = ?
                """,
                (previous[0],),
            ).fetchall()
            previous_state = {
                row[0]: (row[1], int(row[2]))
                for row in previous_rows
            }

        enriched: list[dict[str, Any]] = []
        if capture_status == "COMPLETE":
            for ticker, payload in payloads.items():
                prior = previous_state.get(ticker)
                if prior:
                    qualification_start_date = prior[0]
                    qualification_age_runs = prior[1] + (
                        0 if same_signal_date else 1
                    )
                else:
                    qualification_start_date = signal_date
                    qualification_age_runs = 1

                qualification_age_calendar_days = (
                    parsed_date - _date(qualification_start_date)
                ).days + 1

                enriched.append(
                    {
                        **payload,
                        "ticker": ticker,
                        "qualification_start_date": qualification_start_date,
                        "qualification_age_runs": qualification_age_runs,
                        "qualification_age_calendar_days": (
                            qualification_age_calendar_days
                        ),
                        "baseline_selected": int(ticker in baseline_selected),
                        "baseline_slot_position": baseline_slot_positions.get(ticker),
                    }
                )

        ranked = sorted(enriched, key=_shadow_sort_key)
        shadow_positions = {
            row["ticker"]: index
            for index, row in enumerate(ranked, start=1)
        }

        cursor = conn.execute(
            """
            INSERT INTO buy_new_shadow_capture_runs (
                capture_key, audit_run_id, signal_date, captured_at_utc,
                capture_status, candidate_count, input_candidate_count,
                production_shortlist_count, shadow_only_governed_count,
                capture_version
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                capture_key,
                audit_run_id,
                signal_date,
                captured_at,
                capture_status,
                len(enriched),
                input_candidate_count,
                production_shortlist_count,
                sum(
                    not row["production_shortlist_member"]
                    for row in enriched
                ),
                CAPTURE_VERSION,
            ),
        )
        capture_run_id = int(cursor.lastrowid)

        rows_to_insert = []
        for row in enriched:
            shadow_rank = shadow_positions[row["ticker"]]
            row["shadow_rank"] = shadow_rank
            row["shadow_selected"] = int(shadow_rank <= SHADOW_SLOT_LIMIT)
            rows_to_insert.append(
                (
                    capture_run_id,
                    row["ticker"],
                    row["production_shortlist_member"],
                    row["qualification_start_date"],
                    row["qualification_age_runs"],
                    row["qualification_age_calendar_days"],
                    row["priority_regime"],
                    row["priority_rank"],
                    row["baseline_selected"],
                    row["baseline_slot_position"],
                    row["shadow_rank"],
                    row["shadow_selected"],
                    row["investment_score"],
                    row["technical_score"],
                    row["quality_score"],
                    row["growth_score"],
                    row["confidence_score"],
                    row["evidence_score"],
                    row["entry_quality"],
                    row["valuation"],
                    row["price"],
                    row["price_date"],
                    row["signal"],
                    row["recommendation_id"],
                    json.dumps(row, default=_json_value, sort_keys=True),
                )
            )

        conn.executemany(
            """
            INSERT INTO buy_new_shadow_candidates (
                capture_run_id, ticker, production_shortlist_member,
                qualification_start_date, qualification_age_runs,
                qualification_age_calendar_days,
                priority_regime, priority_rank, baseline_selected,
                baseline_slot_position, shadow_rank, shadow_selected,
                investment_score, technical_score, quality_score,
                growth_score, confidence_score, evidence_score,
                entry_quality, valuation, price, price_date, signal,
                recommendation_id, candidate_json
            )
            VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            rows_to_insert,
        )
        conn.commit()

        return {
            "capture_run_id": capture_run_id,
            "capture_key": capture_key,
            "signal_date": signal_date,
            "capture_status": capture_status,
            "candidate_count": len(enriched),
            "input_candidate_count": input_candidate_count,
            "production_shortlist_count": production_shortlist_count,
            "shadow_only_governed_count": sum(
                not row["production_shortlist_member"]
                for row in enriched
            ),
            "baseline_selected_count": sum(
                row["baseline_selected"] for row in enriched
            ),
            "shadow_selected_count": sum(
                row["shadow_selected"] for row in enriched
            ),
            "shadow_selected_tickers": [
                row["ticker"]
                for row in ranked[:SHADOW_SLOT_LIMIT]
            ],
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
