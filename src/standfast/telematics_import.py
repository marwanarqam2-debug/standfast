"""Telematics CSV import: a tracker export, row by row.

The file contract is one header row --
``registration,recorded_at,odometer_km,latitude,longitude`` plus
optional ``speed_kmh`` and ``ignition`` -- parsed by the shared
CSV table parser, so unknown columns refuse instead of silently
dropping data. Each row lands in its own savepoint: a bad row is
reported with its file line number and code, the good rows still
import, and a dry run runs the identical code in a transaction
that is rolled back, so what it reports is what would happen.
"""

from __future__ import annotations

import re
from pathlib import Path

from standfast.csv_table import parse_csv_table
from standfast.dates import parse_datetime
from standfast.errors import NotFoundError, StandfastError, ValidationError
from standfast.store import Database, Row
from standfast.telematics import insert_ping, parse_latitude, parse_longitude, parse_speed
from standfast.validate import require_actor

PING_COLUMNS = (
    "registration",
    "recorded_at",
    "odometer_km",
    "latitude",
    "longitude",
    "speed_kmh",
    "ignition",
)
_REQUIRED = PING_COLUMNS[:5]
_IGNITION = {
    "1": True,
    "true": True,
    "yes": True,
    "on": True,
    "0": False,
    "false": False,
    "no": False,
    "off": False,
}
_INT = re.compile(r"^-?\d+$")


class _DryRunRollback(Exception):
    pass


def _parse_ignition(text: str | None) -> bool | None:
    if text is None or not text.strip():
        return None
    value = _IGNITION.get(text.strip().lower())
    if value is None:
        raise ValidationError(
            f"ignition must be on/off, true/false, yes/no or 1/0: {text!r}",
            code="telematics_ignition_invalid",
        )
    return value


def import_pings_csv(db: Database, *, actor: str, content: str, dry_run: bool = False) -> Row:
    actor = require_actor(actor)
    rows = parse_csv_table(
        content,
        columns=PING_COLUMNS,
        required=_REQUIRED,
        empty_code="telematics_csv_empty",
        header_code="telematics_csv_invalid",
        unknown_code="telematics_csv_invalid",
        missing_code="telematics_csv_invalid",
        malformed_code="telematics_csv_invalid",
        subject="telematics CSV",
    )
    report: Row = {
        "dry_run": dry_run,
        "total_rows": len(rows),
        "imported": 0,
        "failed": 0,
        "errors": [],
        "exit_code": 0,
    }
    try:
        with db.transaction() as conn:
            vehicles = {
                str(row["registration"]): int(row["id"])
                for row in conn.execute("SELECT id, registration FROM vehicles").fetchall()
            }
            for row_number, raw in rows:
                conn.execute("SAVEPOINT telematics_row")
                try:
                    registration = (raw.get("registration") or "").strip()
                    vehicle_id = vehicles.get(registration)
                    if vehicle_id is None:
                        raise ValidationError(
                            f"no vehicle with registration {registration!r}",
                            code="vehicle_not_found",
                        )
                    odometer_text = (raw.get("odometer_km") or "").strip()
                    if not _INT.match(odometer_text) or int(odometer_text) < 0:
                        raise ValidationError(
                            f"odometer_km must be a whole number of km: {odometer_text!r}",
                            code="telematics_odometer_invalid",
                        )
                    speed_text = (raw.get("speed_kmh") or "").strip()
                    insert_ping(
                        db,
                        conn,
                        actor=actor,
                        vehicle_id=vehicle_id,
                        recorded_at=parse_datetime(
                            (raw.get("recorded_at") or "").strip(), field="recorded at"
                        ),
                        odometer_km=int(odometer_text),
                        latitude_e6=parse_latitude(raw.get("latitude") or ""),
                        longitude_e6=parse_longitude(raw.get("longitude") or ""),
                        speed_kmh_x10=parse_speed(speed_text) if speed_text else None,
                        ignition=_parse_ignition(raw.get("ignition")),
                        source="csv",
                        notes=None,
                    )
                except StandfastError as exc:
                    conn.execute("ROLLBACK TO telematics_row")
                    conn.execute("RELEASE telematics_row")
                    report["failed"] += 1
                    report["errors"].append(
                        {"row": row_number, "code": exc.code, "message": exc.message}
                    )
                    continue
                conn.execute("RELEASE telematics_row")
                report["imported"] += 1
            if dry_run:
                raise _DryRunRollback
            db.audit(
                conn,
                actor,
                "telematics.import",
                "vehicle_ping",
                None,
                {
                    "total_rows": report["total_rows"],
                    "imported": report["imported"],
                    "failed": report["failed"],
                },
            )
    except _DryRunRollback:
        pass
    report["exit_code"] = 1 if report["failed"] else 0
    return report


def import_pings_file(db: Database, *, actor: str, path: str | Path, dry_run: bool = False) -> Row:
    """Import one telematics CSV file by path."""
    source = Path(path)
    try:
        content = source.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise NotFoundError(
            f"telematics file {source} does not exist", code="telematics_file_not_found"
        ) from None
    except UnicodeDecodeError:
        raise ValidationError(
            f"telematics file {source} is not UTF-8 text", code="telematics_file_invalid"
        ) from None
    report = import_pings_csv(db, actor=actor, content=content, dry_run=dry_run)
    report["source"] = str(source)
    return report
