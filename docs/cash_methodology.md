# Cash methodology

## Role

`TBILL_3M` is a reproducible cash-return proxy used when a strategy does not
allocate all capital to ETFs.

It is not presented as an exact replication of a specific money-market fund or
a directly tradable Treasury-bill portfolio.

## Source

The primary series is FRED `DGS3MO`.

FRED `DTB3` is converted from bank-discount basis only for an independent
cross-check. It is not blended into the primary cash return.

## Temporal semantics

For an XNYS session dated `t`, the cash rate available at the regular-session
open is the latest numeric DGS3MO observation whose observation date is
strictly earlier than `t`.

An observation dated `t` is never used at the opening of session `t`.

The selected rate is held constant from that regular-session open until the
following regular-session open.

## Accrual

The interval return is:

    annual_rate_decimal * actual_elapsed_days / 365

Elapsed time is measured between consecutive regular-session opening
timestamps. Weekends and holidays therefore accrue cash returns naturally.

The methodology uses simple interest and ACT/365 Fixed. It does not perform
mark-to-market valuation of a rolling Treasury bill.

## Boundaries

The cash index begins at 1.0 at the opening of 2006-02-06.

The final index value is reported at the opening of 2019-12-31. No return is
calculated from that opening into 2020.

The frozen test remains physically unavailable.
