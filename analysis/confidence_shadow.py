"""
Prospective shadow capture for the deterministic BUY NEW confidence adjustment.

This module writes only to a dedicated sidecar SQLite database:
data/decision_confidence_shadow.db

It never changes a portfolio decision or the main portfolio database.
The first 30 eligible BUY NEW observations are retained.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SHADOW_DB = ROOT / "data" / "decision_confidence_shadow.db"
MAX_OBSERVATIONS = 30
MIN_EVIDENCE = 70.0
MIN_CONFIDENCE = 65.0


def _number(value: Any, default: float = 0.0) -> float:
    try:
        result = float(value)
        return result if result == result and abs(result) != float("inf") else default
    except (TypeError, ValueError):
        return default


def _first(mapping: dict, *keys: str) -> Any:
    for key in keys:
        value = mapping.get(key)
        if value is not None and value != "":
            return value
    return None


def _nested_value(context: dict, *keys: str) -> Any:
    value = _first(context, *keys)
    if value is not None:
        return value
    for section in (
        "ownership", "analysis", "rules_based_decision",
        "recommendation_intelligence", "capital", "portfolio",
        "risk", "historical", "current", "evidence",
        "recommendation", "learning",
    ):
        nested = context.get(section)
        if isinstance(nested, dict):
            value = _first(nested, *keys)
            if value is not None:
                return value
    return None


def record_observation(
    *,
    context: dict,
    action: str,
    evidence_score: float,
    decision_support: str,
    completeness: float,
    completeness_components: dict,
    upstream_confidence: float | None,
    current_confidence: float,
    smooth_confidence: float,
    current_adjustment: float,
    smooth_adjustment: float,
) -> dict:
    """Persist one eligible observation; fail closed without affecting scoring."""
    if str(action).strip().upper() != "BUY NEW":
        return {"recorded": False, "reason": "not_buy_new"}

    evidence = _number(evidence_score)
    if evidence < MIN_EVIDENCE:
        return {"recorded": False, "reason": "below_evidence_floor"}

    ticker = str(_nested_value(context, "Ticker", "ticker", "Symbol", "symbol") or "").strip().upper()
    if not ticker:
        return {"recorded": False, "reason": "missing_ticker"}

    recommendation_id = _nested_value(
        context, "recommendation_id", "Recommendation ID",
        "recommendationId", "recommendation_evidence_id",
    )
    candidate_key = f"{ticker}:{recommendation_id}" if recommendation_id is not None else None

    payload = {
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ticker": ticker,
        "recommendation_id": recommendation_id,
        "candidate_key": candidate_key,
        "action": "BUY NEW",
        "investment_score": _nested_value(context, "Investment Score", "investment_score"),
        "signal": _nested_value(context, "Signal", "signal", "Momentum Signal"),
        "evidence_score": round(evidence, 4),
        "decision_support": str(decision_support),
        "completeness_score": round(_number(completeness), 4),
        "completeness_components": completeness_components,
        "upstream_confidence": upstream_confidence,
        "current_adjustment": current_adjustment,
        "smooth_adjustment": smooth_adjustment,
        "current_confidence": round(_number(current_confidence), 2),
        "smooth_confidence": round(_number(smooth_confidence), 2),
        "current_pass_65": _number(current_confidence) >= MIN_CONFIDENCE,
        "smooth_pass_65": _number(smooth_confidence) >= MIN_CONFIDENCE,
        "risk_score": _nested_value(context, "Risk Score", "risk_score"),
        "portfolio_allocation_pct": _nested_value(context, "Portfolio Allocation %", "allocation_pct", "allocation_percent"),
        "sector_allocation_pct": _nested_value(context, "Sector Allocation %", "sector_allocation_pct"),
        "preferred_learning_horizon": _nested_value(context, "Preferred Learning Horizon", "preferred_learning_horizon"),
        "preferred_learning_observations": _nested_value(context, "Preferred Learning Observations", "preferred_learning_observations"),
        "score_bucket_observations": _nested_value(context, "Score Bucket Observations", "score_bucket_observations"),
    }

    try:
        SHADOW_DB.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(SHADOW_DB, timeout=10) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS confidence_shadow_observations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    captured_at TEXT NOT NULL,
                    ticker TEXT NOT NULL,
                    recommendation_id TEXT,
                    candidate_key TEXT UNIQUE,
                    evidence_score REAL NOT NULL,
                    completeness_score REAL NOT NULL,
                    current_confidence REAL NOT NULL,
                    smooth_confidence REAL NOT NULL,
                    current_pass_65 INTEGER NOT NULL,
                    smooth_pass_65 INTEGER NOT NULL,
                    payload_json TEXT NOT NULL
                )
            """)
            conn.execute("BEGIN IMMEDIATE")
            count = conn.execute(
                "SELECT COUNT(*) FROM confidence_shadow_observations"
            ).fetchone()[0]
            if count >= MAX_OBSERVATIONS:
                return {"recorded": False, "reason": "sample_complete", "count": count}

            if candidate_key:
                exists = conn.execute(
                    "SELECT 1 FROM confidence_shadow_observations WHERE candidate_key = ?",
                    (candidate_key,),
                ).fetchone()
                if exists:
                    return {"recorded": False, "reason": "duplicate_candidate", "count": count}

            conn.execute("""
                INSERT INTO confidence_shadow_observations (
                    captured_at, ticker, recommendation_id, candidate_key,
                    evidence_score, completeness_score, current_confidence,
                    smooth_confidence, current_pass_65, smooth_pass_65, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                payload["captured_at"], ticker,
                str(recommendation_id) if recommendation_id is not None else None,
                candidate_key, payload["evidence_score"], payload["completeness_score"],
                payload["current_confidence"], payload["smooth_confidence"],
                int(payload["current_pass_65"]), int(payload["smooth_pass_65"]),
                json.dumps(payload, sort_keys=True, default=str),
            ))
            return {
                "recorded": True,
                "count": count + 1,
                "remaining": MAX_OBSERVATIONS - count - 1,
                "ticker": ticker,
            }
    except Exception as exc:
        # Shadow failures must never interfere with live decision scoring.
        return {"recorded": False, "reason": "shadow_write_error", "error": str(exc)}


def print_summary() -> None:
    """Print the bounded sample and paired confidence-gate outcomes."""
    if not SHADOW_DB.exists():
        print("SHADOW STATUS: no observations recorded yet.")
        print(f"Expected database: {SHADOW_DB}")
        return
    with sqlite3.connect(SHADOW_DB) as conn:
        rows = conn.execute("""
            SELECT ticker, evidence_score, completeness_score,
                   current_confidence, smooth_confidence,
                   current_pass_65, smooth_pass_65, captured_at
            FROM confidence_shadow_observations
            ORDER BY id
        """).fetchall()
    print(f"SHADOW OBSERVATIONS: {len(rows)}/{MAX_OBSERVATIONS}")
    print("TICKER | EVIDENCE | COMPLETE | CURRENT | SMOOTH | CURRENT PASS | SMOOTH PASS | CAPTURED")
    for row in rows:
        print(
            f"{row[0]} | {row[1]:.2f} | {row[2]:.2f} | {row[3]:.2f} | "
            f"{row[4]:.2f} | {bool(row[5])} | {bool(row[6])} | {row[7]}"
        )
    changed = sum(1 for row in rows if row[5] != row[6])
    print(f"CONFIDENCE-GATE OUTCOMES CHANGED: {changed}")
    print(f"OBSERVATIONS REMAINING: {max(0, MAX_OBSERVATIONS - len(rows))}")


if __name__ == "__main__":
    print_summary()
