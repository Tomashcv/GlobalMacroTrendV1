# GlobalMacroTrendV1 preregistration

## Status

Frozen before the complete development and validation history is downloaded.

Mode: `research_only`.

No profitable strategy or investable edge is currently claimed.

## Primary question

Does a simple long-only monthly absolute-trend rule improve the net
return-risk profile of passive benchmarks when:

- total-return-adjusted prices are used;
- signals are formed only after month-end close;
- execution occurs only at the following regular-session open;
- cash is held explicitly when trends are negative;
- transaction costs are charged on actual traded notional?

## Fixed universe

SPY, QQQ, EFA, EEM, IEF, TLT, GLD, DBC and VNQ.

The common provider coverage begins on 2006-02-06 and is limited by DBC.

No instrument may be added or removed after inspecting validation or frozen-test
performance.

## Primary rule

The primary rule is `absolute_momentum_12m_fixed_sleeves`.

Each ETF controls one ninth of the portfolio. An ETF receives its one-ninth
weight only when its 12-month total return is positive. Otherwise, that sleeve
is allocated to the primary cash instrument.

The portfolio is long-only and unlevered.

## Secondary rules

Two secondary specifications are permitted:

1. ten-month month-end moving-average filter with fixed sleeves;
2. positive 12-month momentum top-three rotation with fixed one-third slots.

They are secondary robustness studies and cannot replace the primary rule merely
because they produce a better historical result.

## Temporal partitions

- Warm-up: 2006-02-06 through 2007-02-28
- Development executions: 2007-03-01 through 2014-12-31
- Validation executions: 2015-01-01 through 2019-12-31
- Frozen-test executions: 2020-01-01 through 2025-12-31
- 2026: incomplete shadow extension only

The frozen-test data must remain physically unavailable to the research
pipeline until development and validation are complete.

## Baselines

- zero-yield cash;
- three-month Treasury-bill cash;
- SPY buy-and-hold;
- monthly 60% SPY / 40% IEF;
- monthly equal-weight across the nine ETFs.

All rebalanced baselines use the same execution calendar, opening prices and
transaction-cost engine as the candidate strategies.

## Costs

Transaction costs are applied to the absolute notional bought and sold.

The preregistered one-way scenarios are 0, 5, 10 and 25 basis points.

The 5-basis-point scenario remains provisional until a separate liquidity and
cost audit is completed.

## Primary evaluation

The project will report:

- CAGR;
- annualized volatility;
- Sharpe relative to Treasury bills;
- Sortino;
- maximum drawdown;
- drawdown duration;
- Calmar;
- annual and monthly returns;
- turnover;
- accumulated costs;
- average and maximum cash allocation;
- contribution by asset and by cash yield.

No result will be accepted solely because it has the highest CAGR or Sharpe.

## Validation requirements

Before opening the frozen test, the primary rule must:

1. pass all temporal, pricing and corporate-action audits;
2. remain positive relative to Treasury bills after provisional primary costs;
3. remain economically viable under the 10-basis-point stress scenario;
4. not depend on a single year or isolated crisis period;
5. show a meaningful return-risk improvement against at least one major
   passive baseline;
6. retain a defensible result when Treasury-bill returns are replaced by
   zero-yield cash.

Failure is an acceptable and reportable conclusion.

## Frozen-test policy

The frozen test may be opened only after:

- implementation tests are green;
- development is complete;
- validation reports are final;
- the experiment configuration is frozen;
- transaction-cost assumptions are frozen;
- the Git commit and design-freeze tag are recorded.

Any later change to the universe, split dates, primary rule or selection policy
requires a new protocol version and cannot silently overwrite V1.
