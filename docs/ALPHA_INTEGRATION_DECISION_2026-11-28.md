# Alpha Selection Integration Decision — 28 November 2026

## Decision

**Do not integrate `alpha-selection-engine` into the production `stock-momentum-agent` at this time.**

The research programme has completed its current decision cycle. Alpha remains a standalone research asset. No production code or policy changes are authorised by the research findings.

## Evidence considered

The final monthly portfolio comparison in Alpha Selection tested four top-20 strategies over 54 common executable monthly rebalances:

| Research strategy | Net CAGR, 0 bps | Volatility | Maximum drawdown |
|---|---:|---:|---:|
| Momentum top 20 | 45.92% | 30.14% | -30.40% |
| High-ATR momentum | 59.86% | 36.37% | -39.95% |
| Conditional-ATR momentum | 59.87% | 34.35% | -37.67% |
| Conditional ATR, inverse-ATR weighted | 50.36% | 29.17% | -31.97% |

Conditional ATR is the most interesting research candidate, but its paired bootstrap intervals are wide and only marginally positive under the 6-month block specification. The high-ATR variant carries materially greater drawdown and volatility. The inverse-ATR weighted variant has a more restrained risk profile but weaker returns.

Crucially, this was a research portfolio comparison, **not a matched evaluation of actual production BUY NEW decisions**. The historical universe is not yet proven point-in-time, dividends are excluded, and sector/industry/beta/liquidity controls are absent. The results therefore do not establish incremental value for the production candidate population.

The preceding fundamental comparison also did not demonstrate an advantage for fundamental-only selection or a fixed 50/50 fundamental/momentum blend.

## Production boundaries — unchanged

- Keep the existing Investment Score weights unchanged.
- Keep `MIN_BUY_SCORE = 75` / the BUY NEW minimum unchanged.
- Preserve existing valuation eligibility and candidate-selection rules.
- Do not add ATR, Alpha scores or fundamental blends to production ranking, eligibility, sizing or decision logic.
- Do not change BUY MORE, portfolio allocation or trade behaviour as a consequence of this research.
- Do not deploy an Alpha shadow overlay on the basis of this portfolio-level research result.

## Next engineering priority

Return focus to the reliability and explainability of the existing production decision process, rather than adding another predictive feature.

In particular, improve historical decision provenance so that an audit record faithfully captures the live score, signal, eligibility inputs and evidence actually used at decision time. This is a prerequisite for any credible historical comparison of alternative BUY NEW rankings.

This is a data/audit reliability priority, not permission to change investment policy or decision outcomes. Any implementation must be separately scoped, tested and approved.

## Reopening Alpha integration

Reconsider Alpha only when a reliable historical BUY NEW baseline can support a pre-specified, like-for-like comparison of baseline selection against conditional-ATR-adjusted ranking. Require 60 sessions as the primary horizon, 20/120 sessions as diagnostics, benchmark-relative returns, realistic costs, downside/risk assessment, coverage reporting and chronological out-of-sample validation.

Until those conditions are met, the integration proposal is closed. The research results are retained as evidence, not production instructions.
