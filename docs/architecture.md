## Temporal feature discipline

> **Rule.** A feature used to predict target day `t+1` at decision time `t`
> (14:00 Warsaw local) must be a value published before `t`. Realized actuals
> for any time ≥ `t+1` are leakage. Forecasts published before `t` (PSE load
> forecast) are valid. This applies to every feature in Silver and Gold
> without exception.

### Why this rule exists

Day-ahead price prediction is a strict forecasting task: at decision time `t`
we know everything published before `t` and nothing else. A model that uses
target-day actuals as features will benchmark well in development and fail in
production, because in production those actuals don't yet exist. This is the
most common reason energy-price forecasting projects produce numbers that
don't reproduce in operations.

### What counts as "before t"

Decision time `t` = 14:00 Europe/Warsaw on day `t`. Our ingestion runs at
13:35 UTC (= 14:35 or 15:35 local depending on DST). By trigger time:

- **Past data** (timestamp < t): valid.
- **Forecasts issued before t** for any future time: valid.
- **Realized values for time ≥ t+1**: invalid — they don't exist at t.

For derived features (lagged prices, rolling means, etc.),
`availability_ts = max(availability_ts of all inputs)`. A 7-day rolling mean
ending on day D is only available once D's prices are published.

### Valid features (whitelist)

- Lagged RCE prices: t−15min, t−1d, t−7d, t−365d, …
- Calendar features: day-of-week, hour-of-day, month, holiday flags
- PSE day-ahead load forecast for t+1 (published with the auction, before t)
- Rolling statistics of past prices: 7d mean, 24h volatility, etc.

### Invalid features (blacklist)

- Realized demand on t+1 (e.g. `/api/zapotrzebowanie-mocy-kse` for the target day)
- Realized wind/solar generation on t+1
- Cross-border flows or balancing prices on t+1
- Anything fetched from PSE with `business_date` ≥ the target day's date

### Enforcement

For every feature added in Silver or Gold:

1. Document its `availability_ts` — the earliest moment at which the value is
   knowable. For PSE-published rows, this is `publication_ts_utc`.
2. Backtests use point-in-time joins: at simulated decision time `t`, only
   join values where `availability_ts < t`.
3. Every new feature in W2+ is paired with an explicit answer to "what is its
   `availability_ts`?" in the Architecture chat before it ships.

A feature that fails any check doesn't ship. No "close enough" exceptions —
leakage costs are large and silent.
