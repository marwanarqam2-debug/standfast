# Fleet telematics log

The telematics log records vehicle position and odometer pings
entered by hand or imported from a tracker export. There is no
external service and no live feed: Standfast stores exactly what
it is given, checks each ping for physical plausibility against
its neighbours, and reconstructs journeys and idling from the
stored pings.

```sh
standfast telematics ping-add --vehicle-id 1 --recorded-at 2027-01-01T08:00 --odometer-km 102400 --latitude 51.500000 --longitude -0.120000 --speed-kmh 42.5 --ignition on
standfast telematics import pings.csv
standfast telematics import pings.csv --dry-run
standfast telematics list --vehicle-id 1
standfast telematics journeys --vehicle-id 1
standfast telematics idle --vehicle-id 1
standfast telematics summary --as-of 2027-01-08 --stale-days 7
```

## Pings and plausibility

Coordinates are decimal text stored as exact integer
microdegrees; more than six decimal places is refused rather
than rounded, and speed is stored in exact tenths of a km/h.
Each new ping is checked against the pings either side of it in
time for the same vehicle:

- the odometer never runs backwards;
- two pings in the same minute must agree;
- the implied speed between neighbours (odometer distance over
  elapsed time, exact rational arithmetic) may not exceed
  160 km/h;
- the odometer distance, plus a stated 500 m GPS tolerance, may
  not be shorter than the straight-line distance between the
  coordinates (a haversine estimate, labelled as such).

A duplicate ping (same vehicle, minute and odometer) is a
conflict, not a second row. CSV import takes
`registration,recorded_at,odometer_km,latitude,longitude` with
optional `speed_kmh,ignition` columns; unknown columns refuse
the file, while bad rows are reported with their file line
number and error code and the good rows still import (exit 1
for a partial import). A dry run runs the identical code and
rolls it back.

## Journeys, idling, staleness

Journeys are reconstructed from consecutive pings: a new
journey starts after a gap over 60 minutes or an ignition
off-to-on transition. Distance is the exact odometer delta;
average speed is an exact fraction rounded to one decimal for
display; the straight-line figure stays labelled an estimate.
Idling counts intervals where the ignition is on and the
vehicle is stationary (speed zero or an unchanged odometer),
each interval capped at 60 minutes so a missing ping cannot
manufacture hours of idle time; the idle share is basis points
of tracked time with the denominator stated.

The summary reports pings, first and last ping, days since the
last ping and odometer variance against the vehicle record per
vehicle. Vehicles with no ping inside the stale window are
named — including vehicles never tracked — and feed a
record-only reminder. Journey and idle reports are only as
current as the pings behind them.
