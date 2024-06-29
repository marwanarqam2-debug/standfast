# Fleet inspections, defects and driver licences

Vehicles are inspected, defects are tracked to rectification, and
drivers hold licences with categories and expiry dates. The gates
are derived from those records at scheduling time — there is no
separate "out of service" flag to forget to clear.

## Inspections and defects

An inspection records who checked the vehicle, when, and every
defect found, each with a severity: `minor`, `major` or
`critical`. The result is derived: any major or critical defect
fails the inspection, otherwise it passes. Defects are repeatable
`--defect item|severity|description` arguments.

```bash
python -m standfast --db yard.db --actor sam fleet inspect \
  --vehicle-id 1 --inspector pat --inspected-on 2026-12-25 \
  --defect "brakes|critical|pedal to floor" \
  --defect "mirror|minor|scratched"
python -m standfast --db yard.db --actor sam fleet inspections --vehicle-id 1
python -m standfast --db yard.db --actor sam fleet defects --status open
```

An **open critical defect takes the vehicle out of service**.
Scheduling a job, delivery or plan that names the vehicle is
refused, naming the defects, until they are rectified. Major
defects fail the inspection but do not block scheduling. A defect
can be linked to the maintenance schedule that will fix it (the
schedule must belong to the same vehicle), and rectification
records who fixed it and when.

```bash
python -m standfast --db yard.db --actor sam fleet defect-link 1 \
  --maintenance-schedule-id 1
python -m standfast --db yard.db --actor sam fleet defect-rectify 1 \
  --rectified-by mech --rectified-on 2026-12-26
python -m standfast --db yard.db --actor sam report vehicle-defects --as-of 2026-12-26
python -m standfast --db yard.db --actor sam report inspection-age --as-of 2026-12-26
```

## Driver licences

Licence categories are the closed list `B`, `BE`, `C1`, `C`, `CE`,
`D1`, `D`. Enforcement is opt-in, like the certification matrix:
while no licence records exist at all, drivers are grandfathered.
Once any licence is recorded, a driver assigned to a vehicle must
hold an active licence, valid on the day, in a category the
vehicle kind requires — flatbeds need `C1`/`C`/`CE`, trucks need
`C`/`CE`, and pickups, vans and other vehicles accept any recorded
category. The gate runs at job scheduling and at delivery plan,
reschedule, load and dispatch.

```bash
python -m standfast --db yard.db --actor sam fleet licence-add \
  --member-id 1 --category C --licence-number LIC-2 \
  --issued-on 2020-01-01 --expires-on 2030-01-01
python -m standfast --db yard.db --actor sam fleet licences --member-id 1
python -m standfast --db yard.db --actor sam report licences --as-of 2026-12-25
```

Licences expiring within 90 days (or already expired) queue an
operations reminder (record only, never sent).

## Vehicle cost

The vehicle cost report combines, per vehicle and period, fuel
cost from the fuel log, maintenance cost from service records on
the vehicle's schedules, and depreciation posted for assets linked
to the vehicle — exact integer cents throughout. Distance comes
from the odometer span of fuel logs in the period; when the
odometer did not move, cost per kilometre is reported as absent,
never as zero.

```bash
python -m standfast --db yard.db --actor sam report vehicle-cost \
  --period-start 2026-12-01 --period-end 2026-12-31
```

Inspections, defects and licences are included in data export,
the metrics snapshot carries a fleet section, and the doctor
checks that inspection results match defect severities, defects
point at the right vehicle and schedule, and active licences
belong to active drivers.
