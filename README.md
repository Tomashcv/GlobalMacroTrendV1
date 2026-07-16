# GlobalMacroTrendV1

Research-only study of monthly trend following and cross-asset rotation using
investable ETF proxies.

## Status

Initial research scaffold. No validated trading edge is claimed.

## Candidate universe

- SPY
- QQQ
- EFA
- EEM
- IEF
- TLT
- GLD
- DBC
- VNQ
- Cash / US Treasury bills

## Research principles

- Temporal splits only
- Development, validation and untouched frozen test
- Signal after the final market close of each month
- Execution no earlier than the next regular-session open
- Total-return-adjusted price history
- Long-only and unlevered
- Explicit cash allocation
- Costs applied to actual traded notional
- Market and passive portfolio baselines
- Simple rules before machine learning
- Fail-closed temporal and corporate-action audits

## Repository policy

The public repository contains code, tests, schemas, configurations and research
documentation.

It does not contain downloaded data, canonical datasets, generated reports,
credentials, caches, virtual environments or provider-restricted material.

## Disclaimer

This repository is for research and educational purposes only. It is not
investment advice and does not claim the existence of a profitable strategy.
