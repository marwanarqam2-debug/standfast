# Weather planning

Standfast has no weather feed and does not pretend to. Every
record is entered by a named person, from whatever source they
trust, and the source text is kept with it. What the system adds
is judgement against configured thresholds, applied the same way
to every scheduled job, so "too windy to erect" is a stated rule
with numbers rather than a feeling.

```sh
standfast weather-plan record --kind forecast --valid-date 2026-12-28 \
  --condition storm --wind-kmh 65 --gust-kmh 90 --rain-mm 12 --source "met office"
standfast weather-plan risk --date-from 2026-12-28 --date-to 2027-01-04
standfast weather-plan postpone 42
standfast weather-plan apply-postpone 42
standfast weather-plan lost-time --date-from 2026-12-01 --date-to 2026-12-31
```

The `weather` command group already records time lost to weather
(`weather record --job-id ... --lost-minutes ...`); planning
records live under `weather-plan` so neither meaning is
stretched. The `forecast` group is demand forecasting.

## Records

A record is an observation (what happened) or a forecast (what
is expected) for one date, optionally for one site; no site
means the general/yard record. Conditions are a closed list
(clear, cloud, rain, snow, fog, frost, heat, storm). Gusts below
sustained wind are refused as incoherent. Recording a newer
record for the same kind, date and site supersedes the old one,
which stays in the table: what was expected, and when it
changed, is part of the planning record.

## Thresholds and risk

Three settings state the limits: `weather.wind_limit_kmh`
(default 50), `weather.gust_limit_kmh` (65) and
`weather.rain_limit_mm` (10). A record meeting or exceeding a
limit breaches it; a storm condition always breaches. Every
judgement names the record and the thresholds behind it.

`weather-plan risk` lists scheduled and in-progress jobs in a
range with derived risk: `at_risk`, `clear`, or `unknown` where
no applicable forecast exists. Unknown is never treated as
safe, and the command exits 1 when any job is at risk or
unknown. A site-specific forecast beats the general record for
that date. Height work (erect, dismantle, deliver, collect) is
flagged on each row.

## Postponement

For an at-risk job, the suggestion is the first later date
within the horizon (default 14 days) whose applicable forecast
is inside every threshold. Dates with no forecast are skipped,
not assumed clear; if the whole horizon breaches or is unknown,
that is stated instead of inventing a date.
`weather-plan apply-postpone` recomputes the suggestion at apply
time and moves the job through the normal reschedule path, so
diary conflicts and hire state are rechecked and times, crew
and vehicle carry over.

## Lost time

`weather-plan lost-time` reports the existing weather-delay
minutes beside active observation breach days and forecast
breach days in the range. The two are reported side by side,
never merged into an invented cost.

Weather records join the JSON export, metrics, KPI snapshots
(`weather_storm_records_30d`), doctor checks, internal reminders
(`notify weather-reminders`, record only), webhooks
(`weather.recorded`) and the API (`weather.*`).
