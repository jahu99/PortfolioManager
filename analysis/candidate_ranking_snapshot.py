"""
Candidate Ranking Snapshot

Purpose
-------

Persists a read-only snapshot of the live investment scan and the
current portfolio summary.

The snapshot exists solely to support offline diagnostics of the
BUY NEW candidate selection pipeline.

It does NOT modify:

    - Investment Score
    - Technical Score
    - Quality Score
    - Growth Score
    - Signals
    - Recommendations
    - Portfolio decisions
    - Final decisions
    - Capital allocation
    - Governance
    - Learning

Architecture
------------

Live Scan Results
        +
Portfolio Summary
        ↓
Diagnostic Snapshot
        ↓
tests/test_candidate_ranking.py

The snapshot allows the candidate-ranking diagnostic to analyse the
exact live scan universe without importing or executing main.py.

Files
-----

The latest snapshot is written to:

    data/candidate_ranking_snapshot.csv

The portfolio snapshot is written to:

    data/candidate_ranking_portfolio_snapshot.csv

"""

from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd


# ============================================================
# CONFIGURATION
# ============================================================

DATA_DIRECTORY = Path("data")

CANDIDATE_SNAPSHOT_FILE = (
    DATA_DIRECTORY
    / "candidate_ranking_snapshot.csv"
)

PORTFOLIO_SNAPSHOT_FILE = (
    DATA_DIRECTORY
    / "candidate_ranking_portfolio_snapshot.csv"
)

PORTFOLIO_DECISIONS_SNAPSHOT_FILE = (
    DATA_DIRECTORY /
    "portfolio_decisions_snapshot.csv"
)

FINAL_PORTFOLIO_DECISIONS_SNAPSHOT_FILE = (
    DATA_DIRECTORY /
    "final_portfolio_decisions_snapshot.csv"
)

# ============================================================
# HELPERS
# ============================================================

def capture_buy_new_selection_pool(results, top_n=200):
    """Deep-copy the complete scored pool before truncating scan results.

    Returns the immutable-for-this-run diagnostic pool and the normal
    top_n scan list. The two lists do not share nested mutable objects.
    """
    full_scan_pool = deepcopy(results)
    truncated_results = results[:top_n]
    return full_scan_pool, truncated_results


def save_candidate_ranking_snapshot(
    results,
    portfolio_summary,
):
    """
    Save the live scan universe and portfolio summary for
    offline candidate-ranking diagnostics.

    Parameters
    ----------

    results:
        Iterable of stock analysis dictionaries or a DataFrame.

    portfolio_summary:
        Current portfolio summary DataFrame or compatible object.

    Returns
    -------

    tuple

        (
            candidate_snapshot_path,
            portfolio_snapshot_path
        )

    """

    # --------------------------------------------------------
    # Ensure data directory exists
    # --------------------------------------------------------

    DATA_DIRECTORY.mkdir(
        parents=True,
        exist_ok=True,
    )

    # --------------------------------------------------------
    # RESULTS
    # --------------------------------------------------------

    if results is None:

        results_df = pd.DataFrame()

    elif isinstance(
        results,
        pd.DataFrame,
    ):

        results_df = results.copy()

    else:

        results_df = pd.DataFrame(
            results
        )

    # --------------------------------------------------------
    # PORTFOLIO
    # --------------------------------------------------------

    if portfolio_summary is None:

        portfolio_df = pd.DataFrame()

    elif isinstance(
        portfolio_summary,
        pd.DataFrame,
    ):

        portfolio_df = portfolio_summary.copy()

    else:

        portfolio_df = pd.DataFrame(
            portfolio_summary
        )

    # --------------------------------------------------------
    # Save scan snapshot
    # --------------------------------------------------------

    results_df.to_csv(
        CANDIDATE_SNAPSHOT_FILE,
        index=False,
    )

    # --------------------------------------------------------
    # Save portfolio snapshot
    # --------------------------------------------------------

    portfolio_df.to_csv(
        PORTFOLIO_SNAPSHOT_FILE,
        index=False,
    )

    print()

    print(
        "CANDIDATE RANKING SNAPSHOT SAVED"
    )

    print(
        f"Candidates: "
        f"{len(results_df)}"
    )

    print(
        f"Portfolio rows: "
        f"{len(portfolio_df)}"
    )

    print(
        f"Candidate snapshot: "
        f"{CANDIDATE_SNAPSHOT_FILE}"
    )

    print(
        f"Portfolio snapshot: "
        f"{PORTFOLIO_SNAPSHOT_FILE}"
    )

    return (

        CANDIDATE_SNAPSHOT_FILE,

        PORTFOLIO_SNAPSHOT_FILE,

    )

# ============================================================

# BUY NEW PIPELINE SNAPSHOT

# ============================================================

def save_buy_new_pipeline_snapshot(

    portfolio_decisions,

    final_portfolio_decisions,

):

    """

    Save the actual production decision outputs used by the
    BUY NEW pipeline diagnostic.

    This captures:

        portfolio_decisions

        final_portfolio_decisions

    The diagnostic must inspect the real production outputs
    rather than attempting to recreate the final decision
    pipeline synthetically.

    """

    DATA_DIRECTORY.mkdir(

        parents=True,

        exist_ok=True,

    )

    # --------------------------------------------------------

    # PORTFOLIO DECISIONS

    # --------------------------------------------------------

    if portfolio_decisions is None:

        portfolio_decisions_df = pd.DataFrame()

    elif isinstance(

        portfolio_decisions,

        pd.DataFrame,

    ):

        portfolio_decisions_df = (

            portfolio_decisions.copy()

        )

    else:

        portfolio_decisions_df = pd.DataFrame(

            portfolio_decisions

        )

    portfolio_decisions_df.to_csv(

        PORTFOLIO_DECISIONS_SNAPSHOT_FILE,

        index=False,

    )

    # --------------------------------------------------------

    # FINAL PORTFOLIO DECISIONS

    # --------------------------------------------------------

    if final_portfolio_decisions is None:

        final_portfolio_decisions_df = pd.DataFrame()

    elif isinstance(

        final_portfolio_decisions,

        pd.DataFrame,

    ):

        final_portfolio_decisions_df = (

            final_portfolio_decisions.copy()

        )

    else:

        final_portfolio_decisions_df = pd.DataFrame(

            final_portfolio_decisions

        )

    final_portfolio_decisions_df.to_csv(

        FINAL_PORTFOLIO_DECISIONS_SNAPSHOT_FILE,

        index=False,

    )

    print()

    print(

        "BUY NEW PIPELINE SNAPSHOTS SAVED"

    )

    print(

        f"Portfolio decisions: "

        f"{PORTFOLIO_DECISIONS_SNAPSHOT_FILE}"

    )

    print(

        f"Final portfolio decisions: "

        f"{FINAL_PORTFOLIO_DECISIONS_SNAPSHOT_FILE}"

    )

    return (

        PORTFOLIO_DECISIONS_SNAPSHOT_FILE,

        FINAL_PORTFOLIO_DECISIONS_SNAPSHOT_FILE,

    )


# ============================================================
# FULL BUY NEW SELECTION INPUT SNAPSHOT
# ============================================================

def save_buy_new_selection_input_snapshot(
    full_scan_pool,
    portfolio_summary,
    selected_candidates,
):
    """Persist the exact full scan input and selector output for audit.

    This is diagnostic-only: it copies the supplied objects and does not
    alter candidate eligibility, ranking, selection, or portfolio decisions.
    A timestamped set of CSVs is written so prior runs are not overwritten.
    """
    DATA_DIRECTORY.mkdir(parents=True, exist_ok=True)
    snapshot_time = datetime.now(timezone.utc)
    captured_at = snapshot_time.isoformat(timespec="microseconds")
    run_id = snapshot_time.strftime("%Y%m%dT%H%M%S%fZ")

    def as_frame(value):
        if value is None:
            return pd.DataFrame()
        if isinstance(value, pd.DataFrame):
            return value.copy()
        return pd.DataFrame(value).copy()

    scan_df = as_frame(full_scan_pool)
    portfolio_df = as_frame(portfolio_summary)
    selected_df = as_frame(selected_candidates)

    scan_df.insert(0, "Snapshot Captured At UTC", captured_at)
    scan_df.insert(0, "Full Scan Source Row", range(0, len(scan_df)))
    scan_df.insert(0, "Full Scan Rank", range(1, len(scan_df) + 1))

    for frame in (portfolio_df, selected_df):
        frame.insert(0, "Snapshot Captured At UTC", captured_at)

    paths = {
        "full_scan_pool": DATA_DIRECTORY / f"buy_new_full_scan_pool_{run_id}.csv",
        "portfolio_at_selection": DATA_DIRECTORY / f"buy_new_portfolio_at_selection_{run_id}.csv",
        "selector_output": DATA_DIRECTORY / f"buy_new_selector_output_{run_id}.csv",
    }
    scan_df.to_csv(paths["full_scan_pool"], index=False)
    portfolio_df.to_csv(paths["portfolio_at_selection"], index=False)
    selected_df.to_csv(paths["selector_output"], index=False)

    print("\nBUY NEW FULL-POOL DIAGNOSTIC SNAPSHOT SAVED")
    print(f"Full scan rows: {len(scan_df)} | selector rows: {len(selected_df)}")
    for label, path in paths.items():
        print(f"{label}: {path}")

    return paths
