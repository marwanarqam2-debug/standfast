# Dispatch planning

Route plans sequence a day's deliveries from a yard. Distances come
from **grid coordinates** — metres east/north of an origin you choose,
recorded per yard and site:

```
standfast grid set yard 1 --x 0 --y 0
standfast grid set site 4 --x 3200 --y -800
```

Grid distance is straight-line. It is an honest estimate for ordering
stops and comparing vehicle assignments, **not road distance**, and
every route output says so. Chargeable transport distance stays the
recorded `distance_metres` on each delivery.

## Routes

```
standfast route plan --date 2026-03-02 --yard-id 1 --deliveries 12,13,14 \
    --vehicle-id 2 --driver-id 5 --start 07:00
standfast route show 1
standfast route confirm 1
standfast route complete 1
standfast route cancel 1 --reason "customer moved the day"
standfast route board --date 2026-03-02
```

Planning orders stops by nearest-neighbour improved with 2-opt
reversals, estimates arrivals from the `dispatch.average_speed_kmh`
and `dispatch.stop_service_minutes` settings, and checks the combined
load against the vehicle's payload and volume. A draft plan reports
problems; **confirming refuses** an overloaded vehicle, an estimated
arrival after a delivery window, or driving-plus-service minutes over
`dispatch.daily_driving_cap_minutes`. Confirming stamps the vehicle
and driver onto the deliveries. Cancelling frees the deliveries to be
routed again.

Deliveries must be scheduled on the plan date, be planned or loaded,
and have a destination with grid coordinates (the hire's site, or the
receiving yard for a transfer); missing coordinates are named, never
guessed.

## Vehicle assignment

```
standfast route optimise --date 2026-03-02 --yard-id 1 \
    --deliveries 12,13,14,15 --vehicles 2,3
```

Exact search over assignments (bounded to 8 deliveries and 4
vehicles), keeping only load-, window- and cap-feasible routes and
minimising total estimated distance, with unassigned deliveries
penalised heavily and reported. It is read-only: it recommends,
`route plan` records.

## Driver hours and fuel

```
standfast report driver-hours --date 2026-03-02
standfast fuel log --vehicle-id 2 --date 2026-03-02 --odometer-km 10420 \
    --litres 55.5 --cost 82.40 --full-tank
standfast fuel list --vehicle-id 2
standfast report fuel
standfast report fuel-monthly --year 2026
```

Driver hours total estimated driving plus service minutes from
confirmed and completed routes against the daily cap. Fuel fills
never move an odometer backwards; consumption (litres/100 km and
cost/km) is measured full-tank to full-tank and reported as
unmeasurable until two full fills exist.

## Settings

| Key | Default | Meaning |
|---|---|---|
| `dispatch.average_speed_kmh` | 40 | Assumed average speed for arrival estimates (5–120) |
| `dispatch.stop_service_minutes` | 30 | Minutes allowed at each stop (0–480) |
| `dispatch.daily_driving_cap_minutes` | 540 | Driving plus service cap per driver per day (60–1440) |

Estimates are only as honest as these inputs: a yard that knows its
urban average is 25 km/h should set it, rather than discovering
missed windows after confirmation.
