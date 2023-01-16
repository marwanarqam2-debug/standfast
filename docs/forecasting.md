# Demand forecasting

Forecasting answers one question: how many units of each component
will be out on hire in the coming weeks, and does the fleet cover it?

```bash
standfast forecast history TUBE-48-3M --weeks 26
standfast forecast component TUBE-48-3M --horizon-weeks 8
standfast forecast backtest TUBE-48-3M --holdout-weeks 8
standfast report stock-out-risk --horizon-weeks 8
standfast report purchase-recommendations --horizon-weeks 8
```

## Demand definition

Demand for a week (Monday to Sunday) is **units out on hire** during
that week: hire lines whose hire is reserved, on hire, off-hired or
closed, started on or before the week's end and not ended before the
week began. Draft and cancelled hires promised nothing and are
excluded. History ends at the last complete week; the current partial
week never drags an average down. Weeks with no demand are zeros,
never missing.

## Model

The model is deliberately plain, and all arithmetic is exact rational
(`fractions.Fraction`) over integer weekly demand — no float drift:

- **Level**: mean of the last `--window-weeks` weeks (default 8).
- **Trend**: least-squares slope over the whole history, units/week.
- **Seasonal index** per calendar month: month mean / overall mean
  (1 when the month has no data).
- **Point forecast** for a future week:
  `max(0, (level + trend x steps_ahead) x seasonal_index[month])`.
- **Interval**: point +/- 1.96 x residual standard deviation of the
  in-sample fit, floored at zero. It states past variability; it is
  not a promise.

At least four weeks of history are required
(`forecast_history_short`); horizons are capped at 52 weeks.

## Risk and purchase recommendations

`report stock-out-risk` compares the forecast **peak** over the
horizon against the fleet that can serve it — serviceable on hand
plus units already on order. (Available stock already subtracts
current commitments, so comparing against available would
double-count today's hires.) Risk is `high` when the peak exceeds
the fleet, `medium` when the stock position is below the reorder
point, `low` when the peak is over 80% of the fleet, else `none`.

`report purchase-recommendations` sizes an order for every component
where the forecast shortfall or the reorder point bites: quantity
rounded up to the cheapest supplier's minimum order, estimated cost
at that supplier's price (`null` when no price is recorded — never
invented), and `order_by`, the latest order date that still lands
stock inside the horizon at the supplier's lead time. When lead time
exceeds the horizon, `order_by` is today: order now or accept the
gap.

## Backtesting

`forecast backtest` holds out the last weeks, forecasts them from
the rest, and scores honestly: MAPE in basis points over holdout
weeks with non-zero actuals (zero weeks counted separately), bias in
units (positive = over-forecast), mean absolute error, and interval
coverage. Run it before trusting a horizon for purchasing.


`report forecast-summary` forecasts each category as one summed
series, so a category total is a forecast of the category rather
than a sum of rounded component forecasts.
