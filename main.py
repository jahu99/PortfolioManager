import pandas as pd
import traceback
from datetime import datetime, timezone

from data.fundamentals import (
    get_fundamentals,
    get_financial_statements,
)

from data.database import (
    initialise_database,
    record_portfolio_snapshot,
    get_open_recommendations,
    save_recommendations,
    save_recommendation_evaluations,
    get_evaluation_history,
)


from data.database_queries import (
    get_performance_summary,
    get_signal_performance,
    get_horizon_performance,
    get_score_performance,
    get_signal_horizon_performance,
    get_score_horizon_performance,
    get_score_bucket_performance,
    get_component_score_performance,
    get_learning_history
)


from analysis.scorer import score_stock
from analysis.quality import score_quality
from analysis.signals import generate_signal
from analysis.recommendations import generate_recommendation


from analysis.rebalance import generate_rebalance_recommendations
from analysis.portfolio_health import calculate_portfolio_health
from analysis.decision_engine import generate_decisions
from analysis.trade_sizing import generate_trade_plan


from analysis.portfolio_recommendations import (
    generate_portfolio_recommendations
)


from analysis.portfolio_analysis import analyse_portfolio
from analysis.sector_analysis import analyse_sectors
from analysis.portfolio_optimizer import optimise_portfolio
from analysis.alerts import generate_alerts


from portfolio.portfolio import get_portfolio
from portfolio.targets import get_targets


from reports.excel_report import create_report


from analysis.outcome_tracker import calculate_evaluations


from analysis.growth import score_growth

from analysis.recommendation_intelligence import (
    generate_recommendation_intelligence
)


from analysis.ai_recommendation import (
    generate_ai_recommendation
)

from analysis.ai_decision_engine import (
    generate_ai_decision
)


from analysis.portfolio_ai import (
    generate_portfolio_review
)

from analysis.portfolio_decision_engine import (
    generate_portfolio_decisions
)

from analysis.portfolio_manager import (
    generate_portfolio_manager_review
)


from analysis.portfolio_growth_engine import (
    generate_growth_plan
)

from analysis.portfolio_context import evaluate_portfolio_context

from analysis.recommendation_learning import (
    calculate_recommendation_learning
)

from analysis.score_calibration import get_calibrated_weights

from analysis.portfolio_enrichment import (
    enrich_portfolio_holdings
)

from data.universe import get_market_universe

from analysis.universe_filter import filter_investable_universe

from analysis.scanner import run_market_scan

from analysis.capital_allocator import (
    generate_capital_allocation
)

from analysis.stock_analyser import analyse_stock

from analysis.weight_optimizer import run_weight_optimizer

from analysis.investment_score import (
    calculate_investment_score
)

from analysis.final_portfolio_decision import (
    generate_final_portfolio_decisions,
)

from analysis.entry_quality import assess_entry_quality

from analysis.market_intelligence import (
    assess_market_intelligence,
)

from analysis.portfolio_recalibration import (
    generate_portfolio_reallocation
)

from analysis.candidate_ranking_snapshot import (

    capture_buy_new_selection_pool,

    save_candidate_ranking_snapshot,

    save_buy_new_pipeline_snapshot,

    save_buy_new_selection_input_snapshot,

)

from analysis.candidate_selection import (
    select_buy_new_candidates,
)

from analysis.buy_new_repeat_cap import (
    record_final_buy_new_decisions,
)

from analysis.valuation import (
    assess_valuation,
    summarise_valuation,
    valuation_diagnostics,
    valuation_threshold_diagnostics,
    valuation_evidence_diagnostics,
)

def main():

    print("MAIN STARTED")


    # ---------------------------------
    # Initialise database
    # ---------------------------------

    initialise_database()

    # ---------------------------------
    # Load calibrated scoring weights
    # ---------------------------------

    calibrated_weights = get_calibrated_weights()

    TECHNICAL_WEIGHT = calibrated_weights["Technical Weight"]
    QUALITY_WEIGHT = calibrated_weights["Quality Weight"]
    GROWTH_WEIGHT = calibrated_weights["Growth Weight"]

    print(
        "CALIBRATED WEIGHTS:",
        calibrated_weights
    )

    # ---------------------------------
    # Update recommendations
    # ---------------------------------

    print(
        "Updating recommendation history"
    )

    # ---------------------------------
    # Evaluate previous recommendations
    # ---------------------------------

    print(
        "Evaluating previous recommendations"
    )

    recommendations_to_evaluate = (
        get_open_recommendations()
    )

    print(
        "OPEN RECOMMENDATIONS COUNT:",
        len(recommendations_to_evaluate)
    )

    print(
        recommendations_to_evaluate.head()
    )

    if (
        recommendations_to_evaluate is not None
        and not recommendations_to_evaluate.empty
    ):

        evaluations = calculate_evaluations(
            recommendations_to_evaluate
        )

        if (
            evaluations is not None
            and not evaluations.empty
        ):

            print(
                f"Evaluation records created: "
                f"{len(evaluations)}"
            )

            save_recommendation_evaluations(
                evaluations
            )

            from data.database import get_connection

            conn = get_connection()

            cursor = conn.cursor()

            cursor.execute(
                "SELECT COUNT(*) FROM outcomes"
            )

            print(
                "OUTCOME COUNT:",
                cursor.fetchone()[0]
            )

            conn.close()

        else:

            print(
                "No evaluation milestones reached"
            )

    else:

        print(
            "No previous recommendations requiring evaluation"
        )

    # ---------------------------------
    # Load recommendation learning data
    #
    # IMPORTANT:
    #
    # These legacy database-query outputs remain in place because
    # the current recommendation engine uses them during the stock
    # scanning phase.
    #
    # The newer governed AI decision layer uses the separate
    # recommendation_learning outputs calculated later in main().
    # ---------------------------------

    performance_summary = pd.DataFrame()
    signal_performance = pd.DataFrame()
    horizon_performance = pd.DataFrame()
    score_performance = pd.DataFrame()
    signal_horizon_performance = pd.DataFrame()
    score_bucket_performance = pd.DataFrame()
    component_score_performance = pd.DataFrame()

    try:

        performance_summary = (
            get_performance_summary()
        )

        signal_performance = (
            get_signal_performance()
        )

        horizon_performance = (
            get_horizon_performance()
        )

        score_performance = (
            get_score_performance()
        )

        signal_horizon_performance = (
            get_signal_horizon_performance()
        )

        score_bucket_performance = (
            get_score_bucket_performance()
        )

        component_score_performance = (
            get_component_score_performance()
        )

        print(
            "Recommendation learning data loaded"
        )

    except Exception as e:

        print(
            f"Learning data unavailable: {e}"
        )

    # ---------------------------------
    # Load universe
    # ---------------------------------

    tickers = get_market_universe()

    tickers = filter_investable_universe(
        tickers
    )

    # ---------------------------------
    # Load portfolio holdings for AI filter
    # ---------------------------------

    holdings = get_portfolio()

    try:
        record_portfolio_snapshot(holdings)
    except Exception as exc:
        print(
            "WARNING: Portfolio snapshot recording failed; "
            f"continuing agent workflow: {exc}"
        )

    portfolio_tickers = (
        holdings["Ticker"].tolist()
    )

    print(
        f"Portfolio holdings loaded: "
        f"{portfolio_tickers}"
    )

    print(
        f"Scanning universe: "
        f"{len(tickers)} stocks"
    )

    # ---------------------------------
    # Technical eligibility gate
    #
    # Do not use Technical Score to
    # determine the final 200 ranking.
    #
    # Technical Score is used only as
    # an eligibility floor. Investment
    # Score performs the final ranking.
    # ---------------------------------

    candidates = run_market_scan(
        tickers,
        limit=len(tickers)
    )

    candidates = [
        candidate
        for candidate in candidates
        if candidate.get(
            "Technical Score",
            0
        ) >= 73
    ]

    print(
        f"TECHNICAL ELIGIBILITY >= 73: "
        f"{len(candidates)} candidates"
    )

    results = []

    # ---------------------------------
    # Scan stocks
    # ---------------------------------

    for candidate in candidates:

        try:

            ticker = candidate["Ticker"]

            df = candidate["df"]

            print(
                f"Scanning {ticker}"
            )

            # ---------------------------------
            # Technical Scoring Engine
            # ---------------------------------

            required_columns = [
                "Close",
                "SMA50",
                "SMA200",
                "RSI",
                "MACD",
                "MACD_signal",
                "Return_3m",
                "Volume",
                "Volume_avg"
            ]

            missing_columns = [
                col
                for col in required_columns
                if col not in df.columns
            ]

            if missing_columns:

                print(
                    f"{ticker} skipped - missing indicators:",
                    missing_columns
                )

                continue

            try:

                score_result = (
                    candidate["Score Result"]
                )

            except Exception as e:

                print(
                    f"SCORER FAILED {ticker}: {e}"
                )

                continue

            technical_score = score_result.get(
                "Technical Score",
                0
            )

            technical_reasons = score_result.get(
                "Technical Reasons",
                []
            )

            trend_score = score_result.get(
                "Trend Score",
                0
            )

            momentum_score = score_result.get(
                "Momentum Score",
                0
            )

            volume_score = score_result.get(
                "Volume Score",
                0
            )

            risk_score = score_result.get(
                "Risk Score",
                0
            )

            print(
                f"{ticker} SCORE RESULT:",
                technical_score,
                technical_reasons[:3]
            )

            fundamentals = get_fundamentals(
                ticker
            )

            valuation = assess_valuation(
                fundamentals
        )

            quality_score, quality_reasons = (
                score_quality(
                    fundamentals
                )
            )

            print(
                "Passed quality"
            )

            growth_results = score_growth(
                fundamentals
            )

            print(
                "Passed growth"
            )

            growth_score = (
                growth_results["Growth Score"]
            )

            growth_reasons = (
                growth_results["Growth Reasons"]
            )

            growth_risks = (
                growth_results["Growth Risks"]
            )

            # ---------------------------------
            # Investment Score
            # ---------------------------------
            #
            # Investment Score is calculated by the
            # central investment_score module.
            #
            # Keeping this calculation in one place
            # prevents different parts of the application
            # from producing different Investment Scores.
            #
            # The scoring engine can be augmented in the
            # future with AI-derived assessment or
            # statistically calibrated inputs, but AI should
            # not directly override the core score without
            # explicit governance.
            # ---------------------------------

            investment_score = (
                calculate_investment_score(
                    technical_score,
                    quality_score,
                    growth_score
                )
            )

            investment_score = float(investment_score)

            signal = generate_signal(
                investment_score,
                quality_score,
                technical_score,
                df
            )

            recommendation = (
                generate_recommendation(
                    ticker=ticker,
                    signal=signal,
                    investment_score=investment_score,
                    technical_score=technical_score,
                    quality_score=quality_score,
                    growth_score=growth_score,
                    technical_reasons=technical_reasons,
                    quality_reasons=quality_reasons,
                    signal_performance=signal_performance,
                    score_bucket_performance=(
                        score_bucket_performance
                    ),
                    security_type="STOCK"
                )
            )

            print(
                "Passed recommendation"
            )

            latest = df.iloc[-1]

            print(
                f"ADDING {ticker}: "
                f"Investment {investment_score}, "
                f"Quality {quality_score}"
            )

            ai_decision = generate_ai_decision(
                {
                    "Investment Score":
                        investment_score,

                    "Confidence Score":
                        recommendation.get(
                            "Confidence Score",
                            0
                        ),

                    "Technical Score":
                        technical_score,

                    "Trend Score":
                        trend_score,

                    "Momentum Score":
                        momentum_score,

                    "Volume Score":
                        volume_score,

                    "Risk Score":
                        risk_score,

                    "Quality Score":
                        quality_score,

                    "Growth Score":
                        growth_score,
                }
            )

            print(
                f"{ticker} AI DECISION: "
                f"{ai_decision}"
            )


            ai_recommendation = (
                generate_ai_recommendation(
                    {
                        "Ticker":
                            ticker,

                        "Signal":
                            signal,

                        "Investment Score":
                            investment_score,

                        "Technical Score":
                            technical_score,

                        "Quality Score":
                            quality_score,

                        "Growth Score":
                            growth_score,

                        "Confidence Score":
                            recommendation[
                                "Confidence Score"
                            ],

                        "RSI":
                            float(
                                latest["RSI"]
                            ),

                        "Revenue Growth":
                            fundamentals.get(
                                "Revenue Growth",
                                0
                            ),

                        "Return on Equity":
                            fundamentals.get(
                                "Return on Equity",
                                0
                            ),

                        "Debt to Equity":
                            fundamentals.get(
                                "Debt to Equity",
                                0
                            ),

                        "Sector":
                            fundamentals.get(
                                "Sector",
                                "Unknown"
                            )
                    }
                )
            )

            entry_quality = assess_entry_quality(df)

            print(
                f"ENTRY QUALITY DEBUG | {ticker} | "
                f"EQ={entry_quality.get('Entry Quality')} | "
                f"SMA50={entry_quality.get('Extension SMA50 %')} | "
                f"SMA200={entry_quality.get('Extension SMA200 %')} | "
                f"5D={entry_quality.get('Return 5D %')} | "
                f"10D={entry_quality.get('Return 10D %')} | "
                f"20D={entry_quality.get('Return 20D %')}"
            )

            print(
                "About to append"
            )

            results.append(
                {
                    "Ticker":
                        ticker,
                    "Name":
                        fundamentals.get(
                            "Name",
                            ticker
                        ),

                    "Signal":
                        signal,

                    # Core Scores
                    "Score":
                        technical_score,

                    "Technical Score":
                        technical_score,

                    "Momentum Score":
                        momentum_score,

                    "Quality Score":
                        quality_score,

                    "Investment Score":
                        investment_score,

                    "Growth Score":
                        growth_score,

                    "Risk Score":
                        risk_score,

                    # Confidence Engine
                    "Confidence":
                        recommendation[
                            "Confidence"
                        ],

                    "Confidence Score":
                        recommendation.get(
                            "Confidence Score",
                            0
                        ),

                    "Confidence Reasons":
                        recommendation.get(
                            "Confidence Reasons",
                            []
                        ),

                    # Price / Technical Data
                    "Price":
                        round(
                            float(
                                latest["Close"]
                            ),
                            2
                        ),

                    # Preserve exact source price and market-data date
                    # for BUY NEW shadow return reconciliation.
                    "Price Raw":
                        float(latest["Close"]),

                    "Price Date":
                        pd.Timestamp(df.index[-1]).date().isoformat(),

                    "RSI":
                        round(
                            float(
                                latest["RSI"]
                            ),
                            1
                        ),

                    "SMA50":
                        round(
                            float(
                                latest["SMA50"]
                            ),
                            2
                        ),

                    "SMA200":
                        round(
                            float(
                                latest["SMA200"]
                            ),
                            2
                        ),

                    "3M Return %":
                        round(
                            float(
                                latest[
                                    "Return_3m"
                                ]
                            ) * 100,
                            2
                        ),

                    # ---------------------------------
                    # BUY NEW Entry Quality — SHADOW
                    # ---------------------------------
                    "Extension SMA50 %":
                        entry_quality[
                            "Extension SMA50 %"
                        ],

                    "Extension SMA200 %":
                        entry_quality[
                            "Extension SMA200 %"
                        ],

                    "Return 5D %":
                        entry_quality[
                            "Return 5D %"
                        ],

                    "Return 10D %":
                        entry_quality[
                            "Return 10D %"
                        ],

                    "Return 20D %":
                        entry_quality[
                            "Return 20D %"
                        ],

                    "Entry Quality":
                        entry_quality[
                            "Entry Quality"
                        ],

                    "Entry Quality Mode":
                        entry_quality[
                            "Entry Quality Mode"
                        ],

                    # Fundamentals
                    "Revenue Growth":
                        fundamentals.get(
                            "Revenue Growth",
                            0
                        ),

                    "Profit Margin":
                        fundamentals.get(
                            "Profit Margin",
                            0
                        ),

                    "Return on Equity":
                        fundamentals.get(
                            "Return on Equity",
                            0
                        ),

                    "Debt to Equity":
                        fundamentals.get(
                            "Debt to Equity",
                            0
                        ),

                    # Valuation — SHADOW

                    "PE Ratio":
                        valuation.get(
                            "PE Ratio"
                        ),

                    "Forward PE":
                        valuation.get(
                            "Forward PE"
                        ),

                    "PEG Ratio":
                        valuation.get(
                            "PEG Ratio"
                        ),

                    "Price to Sales":
                        valuation.get(
                            "Price to Sales"
                        ),

                    "EV to EBITDA":
                        valuation.get(
                            "EV to EBITDA"
                        ),

                    "Free Cash Flow":
                        valuation.get(
                            "Free Cash Flow"
                        ),

                    "Valuation":
                        valuation.get(
                            "Valuation",
                            "UNKNOWN"
                        ),

                    "Valuation Mode":
                        valuation.get(
                            "Valuation Mode",
                            "SHADOW"
                        ),

                    "Sector":
                        fundamentals.get(
                            "Sector",
                            "Unknown"
                        ),
                    "Industry":
                        fundamentals.get(
                            "Industry",
                            "Unknown"
                        ),

                    "Country":
                        fundamentals.get(
                            "Country"
                        ),

                    "Exchange":
                        fundamentals.get(
                            "Exchange"
                        ),

                    "Quote Type":
                        fundamentals.get(
                            "Quote Type"
                        ),

                    # Recommendation Engine
                    "Recommendation Reasons":
                        recommendation[
                            "Reasons"
                        ],

                    "Recommendation Risks":
                        recommendation[
                            "Risks"
                        ],

                    # Growth Engine
                    "Growth Reasons":
                        growth_reasons,

                    "Growth Risks":
                        growth_risks,

                    # ---------------------------------
                    # AI Analyst Layer
                    # ---------------------------------

                    "AI Summary":
                        ai_recommendation[
                            "Summary"
                        ],

                    "AI Investment Thesis":
                        ai_recommendation[
                            "Investment Thesis"
                        ],

                    "AI Strengths":
                        ai_recommendation[
                            "Strengths"
                        ],

                    "AI Risks":
                        ai_recommendation[
                            "Risks"
                        ],

                    "AI Catalysts":
                        ai_recommendation[
                            "Catalysts"
                        ],

                    "AI Holding Period":
                        ai_recommendation[
                            "Holding Period"
                        ],

                    "AI Investor Type":
                        ai_recommendation[
                            "Investor Type"
                        ],

                    "AI Probability":
                        ai_recommendation[
                            "Probability"
                        ],

                    # ---------------------------------
                    # AI Decision Layer
                    # ---------------------------------

                    "AI Decision":
                        ai_decision[
                            "Decision"
                        ],

                    "AI Decision Object":
                        ai_decision,

                    "AI Conviction":
                        ai_decision[
                            "Conviction"
                        ],

                    "AI Conviction Score":
                        ai_decision[
                            "Conviction Score"
                        ],

                    "AI Decision Thesis":
                        ai_decision[
                            "Investment Thesis"
                        ],

                    "AI Decision Risks":
                        (
                            "; ".join(
                                ai_decision[
                                    "Risks"
                                ]
                            )
                            if ai_decision[
                                "Risks"
                            ]
                            else
                            "No material risks identified"
                        ),

                    "AI Action":
                        ai_decision[
                            "Recommended Action"
                        ],

                    "AI Review Triggers":
                        ai_decision[
                            "Review Triggers"
                        ]
                }
            )

            print(
                f"RESULTS COUNT NOW: "
                f"{len(results)}"
            )

        except Exception as e:

            print(
                f"\nERROR processing {ticker}"
            )

            traceback.print_exc()

    #---------------------------------
    # Investment Score candidate ranking
    #
    # Technical Score has already been
    # applied only as an eligibility floor.
    #
    # Investment Score now determines
    # which 200 opportunities proceed
    # into portfolio processing.
    # ---------------------------------

    results = sorted(
        results,
        key=lambda x: x.get(
            "Investment Score",
            0
        ),
        reverse=True
    )

    print(
        f"INVESTMENT RANKING POOL: "
        f"{len(results)}"
    )

    # Capture an independent full scored pool before Top 200 truncation.
    buy_new_selection_pool, results = capture_buy_new_selection_pool(
        results,
        top_n=200,
    )

    print(
        f"TOP 200 INVESTMENT CANDIDATES: "
        f"{len(results)}"
    )

    # ---------------------------------
    # Track already analysed stocks
    # ---------------------------------

    scanned = {
        str(r["Ticker"]).upper()
        for r in results
        if "Ticker" in r
    }

    print(
        "SCANNED STOCK COUNT:",
        len(scanned)
    )

    for ticker in portfolio_tickers:

        # CASH is a portfolio balance, not an investment candidate.
        if str(ticker).upper() == "CASH":
            continue

        if ticker not in scanned:

            try:

                print(
                    "Adding holding to scanner:",
                    ticker
                )

                holding_analysis = analyse_stock(
                    ticker
                )

                if holding_analysis:

                    results.append(
                        holding_analysis
                    )

            except Exception as e:

                print(
                    "Holding enrichment failed:",
                    ticker,
                    e
                )

    # ---------------------------------
    # Valuation Calibration — SHADOW
    # ---------------------------------

    valuation_summary = summarise_valuation(
        results
    )

    print(
        "\nVALUATION CALIBRATION — SHADOW"
    )

    print(
        f"Total analysed: "
        f"{valuation_summary['Total']}"
    )

    print(
        f"UNDERVALUED: "
        f"{valuation_summary['UNDERVALUED']}"
    )

    print(
        f"WELL VALUED: "
        f"{valuation_summary['WELL VALUED']}"
    )

    print(
        f"OVERVALUED: "
        f"{valuation_summary['OVERVALUED']}"
    )

    print(
        f"UNKNOWN: "
        f"{valuation_summary['UNKNOWN']}"
    )

    # ---------------------------------
    # Valuation Classification Detail
    # ---------------------------------

    valuation_details = valuation_diagnostics(
        results
    )

    threshold_counts = valuation_threshold_diagnostics(
        results
    )

    print(
        "\nVALUATION THRESHOLD DIAGNOSTICS — SHADOW"
    )

    for metric, count in threshold_counts.items():

        print(
            f"{metric}: {count}"
        )

    valuation_evidence = valuation_evidence_diagnostics(results)

    print("\nVALUATION EVIDENCE DIAGNOSTICS — SHADOW")

    for item in valuation_evidence:
        print(
            f"{item['Ticker']} | "
            f"Earnings={item['Earnings Expensive']} | "
            f"Growth={item['Growth Expensive']} | "
            f"Enterprise/Revenue={item['Enterprise/Revenue Expensive']}"
        )
    # ---------------------------------
    # Rank stocks
    # ---------------------------------

    print(
        f"RESULTS BEFORE SORT: {len(results)}"
    )



    results = sorted(
        results,
        key=lambda x: x["Investment Score"],
        reverse=True
    )

    print(
        f"RESULTS AFTER SORT: {len(results)}"
    )





    # ---------------------------------
    # Save recommendation history
    # ---------------------------------

    print("\nPRE-SAVE EQ DEBUG")

    for stock in results[:20]:
        print(
            f"PRE-SAVE EQ DEBUG | "
            f"{stock.get('Ticker')} | "
            f"EQ={stock.get('Entry Quality')} | "
            f"SMA50={stock.get('Extension SMA50 %')} | "
            f"SMA200={stock.get('Extension SMA200 %')}"
        )



    save_recommendations(
        results
    )

    print(
        "\nTOP STOCKS"
    )

    for stock in results[:20]:

        print(
            f"{stock['Ticker']} | "
            f"{stock['Signal']} | "
            f"Investment: {stock['Investment Score']} | "
            f"Confidence: {stock['Confidence']}"
        )

    # ---------------------------------
    # Portfolio processing
    # ---------------------------------

    portfolio_summary = None
    sector_summary = None
    portfolio_actions = None
    portfolio_optimisation = None
    rebalance_recommendations = None
    portfolio_health = None
    decisions = None
    trade_plan = None
    portfolio_ai_review = None
    portfolio_decisions = None
    portfolio_manager_review = None
    final_portfolio_decisions = None
    capital_allocation = None
    market_intelligence = pd.DataFrame()
    buy_new_candidates = pd.DataFrame()
    buy_new_shadow_candidates = None
    buy_new_snapshot_paths = None

    try:

        portfolio_summary = analyse_portfolio(
            holdings,
            results
        )

        portfolio_summary = (
            enrich_portfolio_holdings(
                portfolio_summary,
                results
            )
        )

        # ---------------------------------
        # BUY NEW CANDIDATE SELECTION
        #
        # Investment opportunity ranking is
        # performed before portfolio governance.
        # ---------------------------------

        buy_new_signal_date = datetime.now(
            timezone.utc
        ).date().isoformat()

        buy_new_candidates = (
            select_buy_new_candidates(
                pd.DataFrame(buy_new_selection_pool),
                portfolio_summary=portfolio_summary,
                signal_date=buy_new_signal_date,
            )
        )

        # Build a separate, untruncated candidate set for the
        # qualification-age shadow. Production continues to use
        # the existing top-15 candidate shortlist above.
        try:
            buy_new_shadow_candidates = select_buy_new_candidates(
                pd.DataFrame(buy_new_selection_pool),
                portfolio_summary=portfolio_summary,
                top_n=None,
                signal_date=buy_new_signal_date,
            )
            print(
                "BUY NEW QUALIFICATION-AGE SHADOW INPUT:",
                len(buy_new_shadow_candidates),
                "eligible candidates before the production top-15 limit.",
            )
        except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError) as shadow_selection_error:
            buy_new_shadow_candidates = None
            print(
                "BUY NEW QUALIFICATION-AGE SHADOW INPUT INCOMPLETE:",
                type(shadow_selection_error).__name__,
                str(shadow_selection_error),
            )

        # Read-only audit: preserve the exact full scan input.
        # Snapshot failure must never interrupt portfolio processing.
        try:
            buy_new_snapshot_paths = save_buy_new_selection_input_snapshot(
                buy_new_selection_pool,
                portfolio_summary,
                buy_new_candidates,
            )
        except Exception as snapshot_error:
            print(
                "BUY NEW SNAPSHOT ERROR — continuing portfolio analysis:",
                type(snapshot_error).__name__,
                str(snapshot_error),
            )

        # Include selected candidates outside Top 200 downstream.
        if (
            isinstance(buy_new_candidates, pd.DataFrame)
            and not buy_new_candidates.empty
            and "Ticker" in buy_new_candidates.columns
        ):
            full_pool = {
                str(row.get("Ticker", "")).strip().upper(): row
                for row in buy_new_selection_pool
                if str(row.get("Ticker", "")).strip()
            }
            present = {
                str(row.get("Ticker", "")).strip().upper()
                for row in results
                if str(row.get("Ticker", "")).strip()
            }

            for value in buy_new_candidates["Ticker"]:
                ticker = str(value).strip().upper()
                if ticker and ticker not in present and ticker in full_pool:
                    results.append(full_pool[ticker].copy())
                    present.add(ticker)
                    print("Added BUY NEW candidate outside Top 200:", ticker)

        print(

            f"BUY NEW CANDIDATES: "

            f"{len(buy_new_candidates)}"

        )

        print("\nSELECTED BUY NEW CANDIDATES")

        print(
            buy_new_candidates[
                [
                    "Ticker",
                    "Investment Score",
                    "Signal",
                    "Entry Quality",
                    "Quality Score",
                    "Growth Score",
                    "Technical Score",
                    "AI Conviction",
                ]
            ].to_string(index=False)
        )


        portfolio_actions = (
            generate_portfolio_recommendations(
                holdings,
                results
            )
        )

        sector_summary = analyse_sectors(
            portfolio_summary,
            results
        )

        targets = get_targets()

        portfolio_optimisation = (
            optimise_portfolio(
                sector_summary,
                targets
            )
        )

        rebalance_recommendations = (
            generate_rebalance_recommendations(
                portfolio_summary,
                portfolio_optimisation,
                results
            )
        )

        print("\n========== SECTOR SUMMARY ==========")
        print(sector_summary.to_string(index=False))

        print("\n========== PORTFOLIO OPTIMISATION ==========")
        print(portfolio_optimisation.to_string(index=False))

        print("\n========== REBALANCE RECOMMENDATIONS ==========")
        print(rebalance_recommendations.to_string(index=False))


        portfolio_health = (
            calculate_portfolio_health(
                portfolio_summary,
                sector_summary
            )
        )

        if results:

            test_context = (
                evaluate_portfolio_context(
                    results[0],
                    portfolio_summary,
                    sector_summary,
                    portfolio_health
                )
            )

        else:

            test_context = None


        # ---------------------------------
        # Candidate Ranking Diagnostic
        #
        # Persist read-only snapshots of:
        #
        #     - live scan universe
        #     - current portfolio
        #
        # Used by:
        #
        # tests/test_candidate_ranking.py
        #
        # ---------------------------------

        save_candidate_ranking_snapshot(

            results,

            portfolio_summary,

        )

        portfolio_decisions = (
            generate_portfolio_decisions(
                portfolio_summary,
                buy_new_candidates,
                results
            )
        )

        print(
            "\nPORTFOLIO DECISIONS"
        )

        for decision in portfolio_decisions[:10]:

            print(
                decision
            )

        # Convert stock results into dataframe for capital allocator
        #
        # IMPORTANT:
        # Capital Allocation receives the full production
        # opportunity population. It applies its own
        # authoritative BUY NEW / BUY MORE eligibility
        # and allocation logic.
        #
        # Do not restrict this dataframe to Candidate Selection
        # here, as that changes Capital Allocation behaviour.

        opportunities_df = pd.DataFrame(
            results
        )

        capital_allocation = generate_capital_allocation(
            portfolio_summary=portfolio_summary,
            opportunities=opportunities_df,
            portfolio_decisions=portfolio_decisions,
            metadata_source=market_intelligence,
            buy_new_candidates=buy_new_candidates,
        )

        # ========================================================
        # MARKET & EVENT INTELLIGENCE
        #
        # IMPORTANT:
        # Market Intelligence must evaluate the BUY NEW
        # population produced by Capital Allocation.
        #
        # This keeps Market Intelligence aligned with the
        # downstream BUY NEW recommendations rather than
        # independently using Portfolio Decisions.
        # ========================================================

        allocation_df = (

            capital_allocation.get(

                "Capital Allocation",

                pd.DataFrame()

            )

            if isinstance(

                capital_allocation,

                dict

            )

            else pd.DataFrame()

        )

        if allocation_df is None:

            allocation_df = pd.DataFrame()

        if not isinstance(

            allocation_df,

            pd.DataFrame

        ):

            allocation_df = pd.DataFrame(

                allocation_df

            )

        buy_new_allocation = (

            allocation_df[

                allocation_df[

                    "Action"

                ]

                .astype(str)

                .str.upper()

                .eq(

                    "BUY NEW"

                )

            ].copy()

            if (

                not allocation_df.empty

                and

                "Action"

                in allocation_df.columns

            )

            else pd.DataFrame()

        )

        market_intelligence_decisions = (

            buy_new_allocation.to_dict(

                "records"

            )

        )

        print(
            "\nMARKET & EVENT INTELLIGENCE"
        )

        print(
            "\nMARKET INTELLIGENCE BUY NEW POPULATION"
        )

        if not buy_new_allocation.empty:

            print(
                buy_new_allocation[
                    [
                        column
                        for column in [
                            "Ticker",
                            "Action",
                            "Investment Score",
                            "Entry Quality",
                            "Valuation",
                        ]
                        if column in buy_new_allocation.columns
                    ]
                ].to_string(
                    index=False
                )
            )

        else:

            print(
                "No BUY NEW candidates passed to "
                "Market Intelligence."
            )

        market_intelligence = (

            assess_market_intelligence(

                holdings,

                market_intelligence_decisions,

                force_refresh=True

            )

        )

        print(
            f"Market intelligence records: "
            f"{len(market_intelligence)}"
        )

        if not market_intelligence.empty:

            print(
                market_intelligence[
                    [
                        "Ticker",
                        "Name",
                        "Current Portfolio Action",
                        "Existing Holding",
                        "Analyst Recommendation",
                        "Analyst Target Upside %",
                        "Earnings Status",
                    ]
                ].to_string(
                    index=False
                )
            )

        # ========================================================
        # BUY NEW PIPELINE ALIGNMENT DIAGNOSTIC
        # ========================================================

        candidate_selection_tickers = {

            str(ticker).strip().upper()

            for ticker in (

                buy_new_candidates["Ticker"]

                if (

                    isinstance(

                        buy_new_candidates,

                        pd.DataFrame

                    )

                    and

                    "Ticker"

                    in buy_new_candidates.columns

                )

                else []

            )

        }

        capital_allocation_tickers = {

            str(ticker).strip().upper()

            for ticker in (

                buy_new_allocation["Ticker"]

                if (

                    "Ticker"

                    in buy_new_allocation.columns

                )

                else []

            )

        }

        portfolio_decision_tickers = {

            str(

                row.get(

                    "Ticker",

                    ""

                )

            ).strip().upper()

            for row in portfolio_decisions

            if (

                str(

                    row.get(

                        "Action",

                        ""

                    )

                ).strip().upper()

                == "BUY NEW"

            )

        }

        market_intelligence_tickers = {

            str(ticker).strip().upper()

            for ticker in (

                market_intelligence["Ticker"]

                if (

                    not market_intelligence.empty

                    and

                    "Ticker"

                    in market_intelligence.columns

                )

                else []

            )

        }

        print(
            "\n===== BUY NEW PIPELINE ALIGNMENT ====="
        )

        print(
            "Candidate Selection:",
            sorted(candidate_selection_tickers)
        )

        print(
            "Portfolio Decisions:",
            sorted(portfolio_decision_tickers)
        )

        print(
            "Capital Allocation:",
            sorted(capital_allocation_tickers)
        )

        print(
            "Market Intelligence:",
            sorted(market_intelligence_tickers)
        )

        print(
            "Candidate Selection count:",
            len(candidate_selection_tickers)
        )

        print(
            "Portfolio Decisions BUY NEW count:",
            len(portfolio_decision_tickers)
        )

        print(
            "Capital Allocation BUY NEW count:",
            len(capital_allocation_tickers)
        )

        print(
            "Market Intelligence count:",
            len(market_intelligence_tickers)
        )
                        
        decisions = generate_decisions(
            portfolio_summary,
            results,
            rebalance_recommendations
        )

        trade_plan = generate_trade_plan(
            portfolio_summary,
            portfolio_optimisation,
            results
        )

        growth_plan = generate_growth_plan(
            results,
            portfolio_value=(
                portfolio_summary[
                    "Current Value"
                ].sum()
            ),
            current_holdings=(
                portfolio_summary.to_dict(
                    "records"
                )
            )
        )

        print(
            "\nPORTFOLIO GROWTH PLAN"
        )

        print(
            growth_plan.head(10)
        )

        print(
            "ABOUT TO CREATE MANAGER REVIEW"
        )

        portfolio_manager_review = (
            generate_portfolio_manager_review(
                portfolio_summary,
                sector_summary,
                decisions,
                trade_plan,
                portfolio_health
            )
        )

        print(
            "MANAGER REVIEW CREATED"
        )

        print(
            "DEBUG MANAGER REVIEW:",
            portfolio_manager_review
        )

        print(
            "\nPORTFOLIO HEALTH"
        )

        print(
            portfolio_health
        )

        print(
            "\nINVESTMENT DECISIONS"
        )

        print(
            decisions
        )

        print(
            "\nTRADE PLAN"
        )

        print(
            trade_plan
        )

        print(
            "\nAI PORTFOLIO MANAGER REVIEW"
        )

        print(
            portfolio_manager_review
        )

    except Exception as e:

        print(
            "\nPORTFOLIO ANALYSIS ERROR:",
            repr(e)
        )

        traceback.print_exc()

        portfolio_manager_review = None

    # ---------------------------------
    # AI Portfolio Intelligence
    # ---------------------------------

    try:

        portfolio_ai_review = (
            generate_portfolio_review(
                portfolio_summary,
                results
            )
        )

        print(
            "\nAI PORTFOLIO REVIEW"
        )

        for review in portfolio_ai_review:

            print(
                review
            )

    except Exception as e:

        print(
            f"AI Portfolio Intelligence skipped: {e}"
        )

        portfolio_ai_review = []

    # ---------------------------------
    # Final Portfolio Decisions
    # ---------------------------------

    print(
        "\nDEBUG DECISIONS INPUT"
    )

    print(
        decisions
    )

    print(
        "\nDUPLICATE TICKERS"
    )

    if (
        decisions is not None
        and not decisions.empty
    ):

        print(
            decisions[
                decisions.duplicated(
                    subset=["Ticker"],
                    keep=False
                )
            ]
        )

    else:

        print(
            "No portfolio decisions generated"
        )

    # ---------------------------------
    # Final Portfolio Decision
    # ---------------------------------
    #
    # This is the final governed decision layer.
    #
    # IMPORTANT:
    # - portfolio_decisions = deterministic governed proposals
    # - portfolio_ai_review = AI portfolio review
    # - portfolio_manager_review = portfolio manager review
    # - portfolio_health = portfolio risk/health context
    # - capital_allocation = capital constraint/allocation context
    #
    # The final decision engine reconciles these inputs and
    # returns the production Final Decision interface.
    # ---------------------------------

    print(
        "\nPORTFOLIO SUMMARY COLUMNS:",
        portfolio_summary.columns.tolist()
    )

    print(
        "\nPORTFOLIO SUMMARY HEAD:"
    )

    print(
        portfolio_summary.head(10).to_string()
    )

    # ---------------------------------
    # Recommendation Learning
    # ---------------------------------
    #
    # IMPORTANT:
    #
    # This is the current governed learning dataset.
    #
    # Unlike the legacy query outputs used earlier by the
    # recommendation engine, this source is built directly from
    # the persisted recommendation_evaluations table.
    #
    # This learning output is therefore the authoritative source
    # for Recommendation Intelligence and the governed AI
    # portfolio decision layer.
    # ---------------------------------

    print(
        "\nCALCULATING RECOMMENDATION LEARNING"
    )

    recommendation_history = (
        get_evaluation_history()
    )

    recommendation_learning = (
        calculate_recommendation_learning(
            recommendation_history
        )
    )

    if isinstance(
        recommendation_learning,
        dict,
    ):

        for key, value in recommendation_learning.items():

            print(
                f"{key}: {value}"
            )

    else:

        print(
            recommendation_learning
        )

    # ---------------------------------
    # Current learning outputs
    # ---------------------------------
    #
    # Keep these separate from the legacy performance variables.
    #
    # This prevents the newer governed learning data from
    # accidentally altering the existing recommendation engine.
    # ---------------------------------

    learning_signal_performance = (
        recommendation_learning.get(
            "Signal Performance",
            pd.DataFrame()
        )
    )

    learning_score_bucket_performance = (
        recommendation_learning.get(
            "Score Bucket Performance",
            pd.DataFrame()
        )
    )

    learning_component_score_performance = (
        recommendation_learning.get(
            "Component Score Performance",
            pd.DataFrame()
        )
    )

    learning_horizon_performance = (
        recommendation_learning.get(
            "Horizon Learning",
            pd.DataFrame()
        )
    )

    learning_ticker_horizon_performance = (
        recommendation_learning.get(
            "Ticker Horizon Performance",
            pd.DataFrame()
        )
    )

    print(
        "\nTICKER HORIZON LEARNING:",
        learning_ticker_horizon_performance.shape
    )

    if not learning_ticker_horizon_performance.empty:
        print(
            "TICKER HORIZON COLUMNS:",
            learning_ticker_horizon_performance.columns.tolist()
        )
        print(
            learning_ticker_horizon_performance.head(10).to_string(
                index=False
            )
        )
    else:
        print(
            "TICKER HORIZON LEARNING IS EMPTY"
        )

    # ---------------------------------
    # Recommendation Intelligence
    # ---------------------------------
    #
    # IMPORTANT:
    #
    # Recommendation Intelligence consumes the CURRENT
    # recommendation-learning outputs, not the legacy query
    # outputs used during the stock scan.
    # ---------------------------------

    recommendation_intelligence = (
        pd.DataFrame()
    )

    try:

        recommendation_intelligence = (
            generate_recommendation_intelligence(
                results,
                learning_signal_performance,
                learning_score_bucket_performance,
                learning_component_score_performance,
                learning_horizon_performance,
            )
        )

        print(
            "\nRECOMMENDATION INTELLIGENCE CREATED:",
            recommendation_intelligence.shape
        )

    except Exception as e:

        print(
            f"Recommendation Intelligence skipped: {e}"
        )

    # ---------------------------------
    # Final Portfolio Decisions
    # ---------------------------------

    print(
        "\nGENERATING FINAL PORTFOLIO DECISIONS"
    )

    try:

        final_portfolio_decisions = (
            generate_final_portfolio_decisions(
                portfolio_summary=portfolio_summary,
                portfolio_decisions=pd.DataFrame(
                    portfolio_decisions
                ),
                portfolio_ai_review=portfolio_ai_review,
                portfolio_manager_review=portfolio_manager_review,
                portfolio_health=portfolio_health,
                capital_allocation=capital_allocation,
                buy_new_candidates=buy_new_candidates,
                buy_new_shadow_candidates=buy_new_shadow_candidates,
                buy_new_signal_date=buy_new_signal_date,
                recommendation_intelligence=(
                    recommendation_intelligence
                ),
                learning_ticker_horizon_performance=(
                    learning_ticker_horizon_performance
                ),
                market_intelligence=market_intelligence,
            )
        )

        print(
            "FINAL PORTFOLIO DECISIONS GENERATED:",
            type(final_portfolio_decisions)
        )

        audit_run_id = None

        if isinstance(
            final_portfolio_decisions,
            pd.DataFrame
        ):
            audit_run_id = (
                final_portfolio_decisions.attrs.get(
                    "audit_run_id"
                )
            )

    except Exception as e:

        print(
            "FINAL PORTFOLIO DECISION ERROR:",
            e
        )

        traceback.print_exc()

        final_portfolio_decisions = []

    print(
        "\nFINAL PORTFOLIO DECISIONS"
    )

    print(
        final_portfolio_decisions
    )


    # ---------------------------------

    # BUY NEW PRODUCTION PIPELINE

    # SNAPSHOT

    #

    # Persist the actual production outputs

    # so the diagnostic can trace BUY NEW

    # candidates through the complete

    # production decision chain.

    # ---------------------------------

    # Persist only confirmed final BUY NEW actions.
    # Shortlisted candidates and rejected proposals do not consume the cap.
    try:
        recorded_repeat_cap = record_final_buy_new_decisions(
            final_portfolio_decisions,
            signal_date=buy_new_signal_date,
        )
        print(
            "BUY NEW REPEAT CAP HISTORY: "
            f"{recorded_repeat_cap} confirmed selections recorded."
        )
    except Exception as repeat_cap_error:
        print(
            "CRITICAL BUY NEW REPEAT CAP HISTORY ERROR:",
            type(repeat_cap_error).__name__,
            str(repeat_cap_error),
        )
        raise

    save_buy_new_pipeline_snapshot(

        portfolio_decisions,

        final_portfolio_decisions,

    )


    # ---------------------------------
    # Portfolio Reallocation
    # ---------------------------------

    # ---------------------------------
    # SHADOW FINANCIAL STATEMENT EVIDENCE
    #
    # Collect annual statements for existing holdings and
    # final-decision candidates.
    #
    # This data is passed only to the advisory SHADOW
    # risk assessment. It does not enter Investment Score,
    # production decisions, eligibility or allocation.
    # ---------------------------------

    financial_statements_by_ticker = {}

    financial_statement_tickers = set()
    identified_etf_tickers = set()

    for source_frame in (
        portfolio_summary,
        final_portfolio_decisions,
    ):

        if (
            not isinstance(source_frame, pd.DataFrame)
            or source_frame.empty
            or "Ticker" not in source_frame.columns
        ):
            continue

        for source_row in source_frame.to_dict("records"):

            statement_ticker = str(
                source_row.get("Ticker", "")
            ).strip().upper()

            if (
                not statement_ticker
                or statement_ticker == "CASH"
            ):
                continue

            instrument_type_values = [
                source_row.get("Asset Type", ""),
                source_row.get("Security Type", ""),
                source_row.get("Instrument Type", ""),
                source_row.get("Quote Type", ""),
            ]

            instrument_type_text = " ".join(
                str(value).upper()
                for value in instrument_type_values
                if value is not None
            )

            if any(
                marker in instrument_type_text
                for marker in (
                    "ETF",
                    "ETP",
                    "EXCHANGE TRADED FUND",
                    "EXCHANGE-TRADED FUND",
                )
            ):
                identified_etf_tickers.add(
                    statement_ticker
                )
            else:
                financial_statement_tickers.add(
                    statement_ticker
                )

    # Exclude any ticker identified as an ETF in either source.
    financial_statement_tickers -= identified_etf_tickers

    for statement_ticker in sorted(
        financial_statement_tickers
    ):

        try:
            financial_statements_by_ticker[statement_ticker] = (
                get_financial_statements(statement_ticker)
            )

        except Exception as exc:

            financial_statements_by_ticker[statement_ticker] = {
                "Ticker": statement_ticker,
                "Status": "UNAVAILABLE",
                "Source": "Yahoo Finance via yfinance",
                "Annual": {},
                "Errors": [
                    f"{type(exc).__name__}: {exc}"
                ],
            }

    print(
        "SHADOW FINANCIAL STATEMENT COVERAGE:",
        len(financial_statements_by_ticker),
        "securities collected;",
        len(identified_etf_tickers),
        "identified ETFs excluded."
    )

    # ------------------------------------------------------------
    # SHADOW MARKET BREADTH PRICE HISTORY REFRESH
    # ------------------------------------------------------------
    # Refresh the active S&P 500 universe before the advisory
    # assessment. Existing cache freshness logic controls downloads.
    # Failures must not interrupt the portfolio review.

    print("\\nREFRESHING SHADOW MARKET BREADTH PRICE HISTORY")

    try:
        from data import market_data

        breadth_universe = pd.read_csv(
            "data/cache/market_breadth/sp500_constituents.csv"
        )

        required_columns = {"Ticker", "Effective To"}
        missing_columns = required_columns - set(breadth_universe.columns)

        if missing_columns:
            print(
                "SHADOW BREADTH REFRESH SKIPPED: missing columns:",
                sorted(missing_columns),
            )
        else:
            active_rows = breadth_universe[
                breadth_universe["Effective To"]
                .fillna("")
                .astype(str)
                .str.strip()
                .eq("")
            ]

            constituent_tickers = set(
                active_rows["Ticker"]
                .dropna()
                .astype(str)
                .str.strip()
                .loc[lambda values: values.ne("")]
                .unique()
            )

            benchmark_tickers = {
                "SPY",
                "RSP",
                "IWM",
                "QQQ",
            }

            breadth_tickers = sorted(
                constituent_tickers | benchmark_tickers
            )

            current_count = 0
            non_current_count = 0
            unavailable_count = 0

            for breadth_ticker in breadth_tickers:
                try:
                    prices = market_data.get_stock_data(
                        breadth_ticker,
                        period="2y",
                    )

                    if (
                        isinstance(prices, pd.DataFrame)
                        and not prices.empty
                        and market_data._cache_is_current(prices)
                    ):
                        current_count += 1
                    elif isinstance(prices, pd.DataFrame) and not prices.empty:
                        non_current_count += 1
                    else:
                        unavailable_count += 1

                except Exception as exc:
                    unavailable_count += 1
                    print(
                        "SHADOW BREADTH REFRESH FAILED:",
                        breadth_ticker,
                        type(exc).__name__,
                        str(exc),
                    )

            print(
                "SHADOW BREADTH PRICE REFRESH:",
                len(breadth_tickers),
                "constituent/benchmark tickers;",
                current_count,
                "current 2-year histories;",
                non_current_count,
                "non-current histories;",
                unavailable_count,
                "unavailable or failed.",
            )

    except Exception as exc:
        print(
            "SHADOW BREADTH REFRESH ERROR — continuing portfolio review:",
            type(exc).__name__,
            str(exc),
        )

    # ------------------------------------------------------------
    # SHADOW MACRO / MARKET RISK EVIDENCE PRICE REFRESH
    #
    # Refresh source caches here. The risk assessment itself remains
    # cache-only and does not perform network retrieval.
    # ------------------------------------------------------------

    print("\\nREFRESHING SHADOW RISK EVIDENCE PRICE HISTORY")

    try:
        from data import market_data

        risk_evidence_refresh_groups = {
            # The macro composite reads these exact 1y cache files.
            "1y": ["^TNX", "CL=F", "HYG", "LQD"],

            # Broad-market stress assessment needs longer history.
            "2y": ["^GSPC", "QQQ", "^VIX"],
        }

        risk_refresh_current = 0
        risk_refresh_non_current = 0
        risk_refresh_unavailable = 0

        for period, tickers in risk_evidence_refresh_groups.items():
            for ticker in tickers:
                try:
                    prices = market_data.get_stock_data(
                        ticker,
                        period=period,
                        force_refresh=(ticker == "^VIX"),
                    )

                    if (
                        isinstance(prices, pd.DataFrame)
                        and not prices.empty
                        and market_data._cache_is_current(prices)
                    ):
                        risk_refresh_current += 1

                    elif isinstance(prices, pd.DataFrame) and not prices.empty:
                        risk_refresh_non_current += 1

                    else:
                        risk_refresh_unavailable += 1

                except Exception as exc:
                    risk_refresh_unavailable += 1
                    print(
                        "SHADOW RISK PRICE REFRESH FAILED:",
                        ticker,
                        type(exc).__name__,
                        str(exc),
                    )

        print(
            "SHADOW RISK EVIDENCE PRICE REFRESH:",
            risk_refresh_current,
            "usable (date-current, OHLC-valid);",
            risk_refresh_non_current,
            "non-current;",
            risk_refresh_unavailable,
            "unavailable or failed.",
        )

    except Exception as exc:
        print(
            "SHADOW RISK EVIDENCE REFRESH ERROR — continuing:",
            type(exc).__name__,
            str(exc),
        )

    print(
        "\nGENERATING PORTFOLIO REALLOCATION"
    )

    try:


        portfolio_reallocation = generate_portfolio_reallocation(
            final_portfolio_decisions=final_portfolio_decisions,
            portfolio_value=portfolio_summary["Current Value"].sum(),
            market_intelligence=market_intelligence,
            financial_statements_by_ticker=(
                financial_statements_by_ticker
            ),
        )

        print(
            "PORTFOLIO REALLOCATION GENERATED:",
            type(portfolio_reallocation)
        )

    except Exception as e:

        print(
            "PORTFOLIO REALLOCATION ERROR:",
            e
        )

        traceback.print_exc()

        portfolio_reallocation = pd.DataFrame()

    print(
        "\nPORTFOLIO REALLOCATION"
    )

    print(
        portfolio_reallocation
    )

    # ---------------------------------
    # Alerts
    # ---------------------------------

    alerts = generate_alerts(
        portfolio_summary,
        results
    )

    if alerts is None:

        alerts = pd.DataFrame()

    # =====================================================
    # ADAPTIVE WEIGHT OPTIMISATION
    # =====================================================

    weight_learning = (
        run_weight_optimizer()
    )

    print(
        "\nOPTIMISED SCORING WEIGHTS"
    )

    print(
        weight_learning[
            "Recommended Weights"
        ]
    )

    print(
        "\n===== REPORT INPUT CHECK ====="
    )

    print(
        "Results:",
        len(results)
    )

    print(
        "Portfolio Summary:",
        type(portfolio_summary),
        getattr(
            portfolio_summary,
            "shape",
            None
        )
    )

    print(
        "Sector Summary:",
        type(sector_summary),
        getattr(
            sector_summary,
            "shape",
            None
        )
    )

    print(
        "Portfolio Actions:",
        type(portfolio_actions),
        getattr(
            portfolio_actions,
            "shape",
            None
        )
    )

    print(
        "Portfolio Optimisation:",
        type(portfolio_optimisation),
        getattr(
            portfolio_optimisation,
            "shape",
            None
        )
    )

    print(
        "Rebalance:",
        type(rebalance_recommendations),
        getattr(
            rebalance_recommendations,
            "shape",
            None
        )
    )

    print(
        "Portfolio Health:",
        portfolio_health
    )

    print(
        "Decisions:",
        type(decisions)
    )

    print(
        "Trade Plan:",
        type(trade_plan)
    )

    print(
        "AI Review:",
        type(portfolio_ai_review)
    )

    print(
        "Manager Review:",
        type(portfolio_manager_review)
    )

    print(
        "Recommendation Intelligence:",
        type(recommendation_intelligence),
        getattr(
            recommendation_intelligence,
            "shape",
            None
        )
    )

    print(
        "Recommendation Learning:",
        type(recommendation_learning)
    )

    # ---------------------------------
    # Portfolio Growth Plan Safety
    # ---------------------------------

    if "growth_plan" not in locals():

        growth_plan = pd.DataFrame()

    # ---------------------------------
    # Portfolio Reallocation Safety
    # ---------------------------------

    if "portfolio_reallocation" not in locals():

        portfolio_reallocation = {
            "reallocation": pd.DataFrame(),
            "summary": {}
        }


    # ---------------------------------
    # Excel report
    # ---------------------------------

    create_report(
        results,
        portfolio_summary,
        alerts,
        sector_summary,
        portfolio_actions,
        portfolio_optimisation,
        rebalance_recommendations,
        portfolio_health,
        capital_allocation,
        market_intelligence,
        portfolio_reallocation,
        decisions,
        trade_plan,
        performance_summary,
        signal_performance,
        horizon_performance,
        score_performance,
        score_bucket_performance,
        component_score_performance,
        signal_horizon_performance,
        recommendation_intelligence,
        portfolio_ai_review,
        portfolio_manager_review,
        growth_plan,
        final_portfolio_decisions,
        recommendation_learning,
        buy_new_snapshot_paths=buy_new_snapshot_paths,
    )

    print(
        "\nReport complete"
    )


if __name__ == "__main__":
    main()
