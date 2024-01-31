"""Operational documents: delivery note and handover certificate.

The delivery note replaces the old hand-rolled text renderer in
``standfast.delivery_note`` (deleted): the structured note data is
unchanged, rendering goes through the shared document core, so the
note gains the company profile, HTML output and numbering for free.
"""

from __future__ import annotations

from datetime import date

from standfast.cross_hire import get_cross_hire
from standfast.delivery_note import delivery_note
from standfast.documents.builders import _party, _site_line
from standfast.documents.core import lines_section, new_document, table_section
from standfast.errors import NotFoundError, StateError
from standfast.money import format_money
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.subcontractor_work import get_work_order
from standfast.training_courses import get_session
from standfast.transfers import get_transfer

_TITLES = {
    "delivery": "Delivery Note",
    "collection": "Collection Note",
    "transfer": "Transfer Note",
}


def delivery_note_document(db: Database, delivery_id: int, *, issued_on: date | None = None) -> Row:
    """Delivery/collection/transfer note as a document."""
    note = delivery_note(db, delivery_id)
    meta = [
        ("Status", str(note["status"])),
        ("Date", f"{note['scheduled_date']} {note['window_start']}-{note['window_end']}"),
        ("Vehicle", str(note["vehicle_registration"] or "-")),
        ("Driver", str(note["driver_name"] or "-")),
        ("Distance", f"{note['distance_km']} km"),
    ]
    if note["hire_reference"]:
        meta.append(("Hire", str(note["hire_reference"])))
    if note["site_name"]:
        meta.append(("Site", str(note["site_name"])))
    if note["from_yard_name"] or note["to_yard_name"]:
        meta.append(
            (
                "Route",
                f"{note['from_yard_name'] or '-'} to {note['to_yard_name'] or '-'}",
            )
        )
    rows = []
    for line in note["lines"]:
        rows.append(
            [
                str(line["sku"]),
                str(line["component_name"]),
                str(line["quantity"]),
                str(line["loaded_quantity"]),
                str(line["delivered_quantity"]),
                str(line["line_weight_kg"]),
                str(line["condition_notes"] or "-"),
            ]
        )
    charge = note["charge"]
    notes = [
        f"Totals: {note['total_quantity']} units, {note['total_weight_kg']} kg",
        f"Charge: base {format_money(int(charge['base_cents']))} + "
        f"distance {format_money(int(charge['distance_cents']))} + "
        f"waiting {format_money(int(charge['waiting_cents']))} "
        f"({charge['waiting_minutes']} min) = "
        f"{format_money(int(charge['total_cents']))}",
    ]
    proof = note["proof"]
    if proof["received_by"]:
        notes.append(f"Received by: {proof['received_by']} at {proof['delivered_at']}")
    if note["notes"]:
        notes.append(str(note["notes"]))
    return new_document(
        db,
        kind="delivery_note",
        title=_TITLES[str(note["kind"])],
        reference=str(note["reference"]),
        party_name=str(note["customer_name"] or note["to_yard_name"] or "-"),
        issued_on=issued_on,
        meta=meta,
        sections=[
            table_section(
                "Lines",
                [
                    "SKU",
                    "Description",
                    "Qty",
                    "Loaded",
                    "Delivered",
                    "Weight kg",
                    "Condition",
                ],
                rows,
            )
        ],
        totals=[("Charge total", int(charge["total_cents"]))],
        notes=notes,
    )


def handover_certificate_document(
    db: Database,
    *,
    inspection_id: int | None = None,
    hire_id: int | None = None,
    issued_on: date | None = None,
) -> Row:
    """Handover certificate from an inspection (default: hire's latest).

    States the inspection result, next due date and every defect
    with its status, so the receiving party signs against the same
    record the inspector wrote.
    """
    with db.read() as conn:
        if inspection_id is not None:
            inspection = fetch_one(
                conn,
                "SELECT i.*, h.reference AS hire_reference, h.customer_id, h.site_id,"
                " h.start_date, h.expected_end_date FROM inspections i"
                " JOIN hires h ON h.id = i.hire_id WHERE i.id = ?",
                (inspection_id,),
            )
            if inspection is None:
                raise NotFoundError(
                    f"inspection {inspection_id} does not exist",
                    code="inspection_not_found",
                )
        elif hire_id is not None:
            hire = fetch_one(conn, "SELECT id FROM hires WHERE id = ?", (hire_id,))
            if hire is None:
                raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
            inspection = fetch_one(
                conn,
                "SELECT i.*, h.reference AS hire_reference, h.customer_id, h.site_id,"
                " h.start_date, h.expected_end_date FROM inspections i"
                " JOIN hires h ON h.id = i.hire_id WHERE i.hire_id = ?"
                " ORDER BY i.inspected_on DESC, i.id DESC LIMIT 1",
                (hire_id,),
            )
            if inspection is None:
                raise StateError(
                    f"hire {hire_id} has no inspection to certify",
                    code="handover_no_inspection",
                )
        else:
            raise StateError(
                "handover certificate needs an inspection or a hire",
                code="handover_target_required",
            )
        defects = fetch_all(
            conn,
            "SELECT * FROM inspection_defects WHERE inspection_id = ?"
            " ORDER BY CASE severity WHEN 'critical' THEN 0"
            "   WHEN 'major' THEN 1 ELSE 2 END, id",
            (inspection["id"],),
        )
    name, lines = _party(db, int(inspection["customer_id"]))
    meta = [
        ("Hire", str(inspection["hire_reference"])),
        ("Hire period", f"{inspection['start_date']} to {inspection['expected_end_date']}"),
        ("Inspected on", str(inspection["inspected_on"])),
        ("Inspector", str(inspection["inspector"])),
        ("Result", str(inspection["result"])),
        ("Next inspection due", str(inspection["next_due_date"])),
    ]
    site = _site_line(db, inspection["site_id"])
    if site:
        meta.append(("Site", site.removeprefix("Site: ")))
    if inspection["override_reason"]:
        meta.append(("Override reason", str(inspection["override_reason"])))
    sections: list[Row] = []
    if defects:
        sections.append(
            table_section(
                "Defects",
                ["Severity", "Description", "Status", "Resolution"],
                [
                    [
                        str(d["severity"]),
                        str(d["description"]),
                        str(d["status"]),
                        str(d["resolution_note"] or "-"),
                    ]
                    for d in defects
                ],
            )
        )
    else:
        sections.append(lines_section("Defects", ["No defects recorded."]))
    notes = [
        "The scaffold was inspected on the date shown with the result "
        "stated. The next statutory inspection is due on the date "
        "shown; defects listed as open must be remedied before use "
        "where their severity requires it.",
        "Signed (inspector): ______________________    "
        "Signed (receiving party): ______________________",
    ]
    if inspection["notes"]:
        notes.insert(0, str(inspection["notes"]))
    return new_document(
        db,
        kind="handover_certificate",
        title="Handover Certificate",
        reference=f"inspection-{inspection['id']}",
        party_name=name,
        party_lines=lines,
        issued_on=issued_on,
        meta=meta,
        sections=sections,
        notes=notes,
    )


def transfer_note_document(db: Database, order_id: int, *, issued_on: date | None = None) -> Row:
    """Yard-to-yard transfer note: what left, what arrived, variance.

    The receiving yard signs against the in-transit column; variance
    already declared is shown, never hidden in the received count.
    """
    order = get_transfer(db, order_id)
    meta = [
        ("Status", str(order["status"])),
        ("From yard", str(order["from_yard_name"])),
        ("To yard", str(order["to_yard_name"])),
    ]
    if order.get("dispatched_at"):
        meta.append(("Dispatched", str(order["dispatched_at"])))
    rows = [
        [
            str(line["sku"]),
            str(line["component_name"]),
            str(line["source_location_code"]),
            str(line["condition_pool"]),
            str(line["quantity"]),
            str(line["received_quantity"]),
            str(line["variance_quantity"]),
            str(line["in_transit"]),
        ]
        for line in order["lines"]
    ]
    notes = [
        f"Totals: {order['total_quantity']} units, "
        f"{order['total_received']} received, "
        f"{order['total_variance']} variance, "
        f"{order['total_in_transit']} in transit"
    ]
    if order.get("notes"):
        notes.append(str(order["notes"]))
    return new_document(
        db,
        kind="transfer_note",
        title="Transfer Note",
        reference=str(order["reference"]),
        party_name=str(order["to_yard_name"]),
        issued_on=issued_on,
        meta=meta,
        sections=[
            table_section(
                "Lines",
                [
                    "SKU",
                    "Description",
                    "Source",
                    "Pool",
                    "Qty",
                    "Received",
                    "Variance",
                    "In transit",
                ],
                rows,
            )
        ],
        notes=notes,
    )


def subcontractor_work_order_document(
    db: Database, work_order_id: int, *, issued_on: date | None = None
) -> Row:
    """Work order as issued to the firm: agreed price frozen, sign-off
    block shown once completed. The firm invoices against this."""
    order = get_work_order(db, work_order_id)
    meta = [
        ("Status", str(order["status"])),
        ("Scheduled", str(order["scheduled_date"])),
        ("Issued by", str(order["issued_by"])),
    ]
    if order.get("job_reference"):
        meta.append(("Job", str(order["job_reference"])))
    if order.get("hire_reference"):
        meta.append(("Hire", str(order["hire_reference"])))
    if order.get("signed_off_by"):
        meta.append(("Signed off by", str(order["signed_off_by"])))
    notes = [str(order["description"])]
    if order.get("cancel_reason"):
        notes.append(f"Cancelled: {order['cancel_reason']}")
    return new_document(
        db,
        kind="subcontractor_work_order",
        title="Subcontractor Work Order",
        reference=str(order["reference"]),
        party_name=str(order["subcontractor_name"]),
        issued_on=issued_on,
        meta=meta,
        sections=[lines_section("Work", [str(order["description"])])],
        totals=[("Agreed price", int(order["agreed_price_cents"]))],
        notes=notes[1:],
    )


def cross_hire_note_document(db: Database, order_id: int, *, issued_on: date | None = None) -> Row:
    """Cross-hire note to the owning firm: quantities borrowed,
    returned and written off, with the period cost to date."""
    order = get_cross_hire(db, order_id, as_of=issued_on)
    meta = [
        ("Status", str(order["status"])),
        ("Component", f"{order['sku']} {order['component_name']}"),
        ("Period", f"{order['period_from']} to {order['period_to']}"),
        ("Weekly rate", format_money(int(order["weekly_rate_cents"]))),
    ]
    if order.get("supplier_reference"):
        meta.append(("Supplier reference", str(order["supplier_reference"])))
    rows = [
        [
            str(order["quantity"]),
            str(order["received_quantity"]),
            str(order["returned_quantity"]),
            str(order["written_off_quantity"]),
            str(order["on_hand_quantity"]),
        ]
    ]
    notes = []
    if order.get("overdue"):
        notes.append(f"Overdue by {order['days_overdue']} day(s) at the weekly rate.")
    if order.get("cancel_reason"):
        notes.append(f"Cancelled: {order['cancel_reason']}")
    return new_document(
        db,
        kind="cross_hire_note",
        title="Cross-Hire Note",
        reference=str(order["reference"]),
        party_name=str(order["supplier_name"]),
        issued_on=issued_on,
        meta=meta,
        sections=[
            table_section(
                "Quantities", ["Ordered", "Received", "Returned", "Written off", "On hand"], rows
            )
        ],
        totals=[("Period cost", int(order["period_cost_cents"]))],
        notes=notes,
    )


def training_attendance_document(
    db: Database, session_id: int, *, issued_on: date | None = None
) -> Row:
    """Attendance sheet for a completed training session.

    Evidence, not a card: the sheet records who attended and their
    result, and names any certification granted at completion.
    """
    session = get_session(db, session_id)
    if session["status"] != "completed":
        raise StateError(
            f"training session {session_id} is {session['status']};"
            " attendance sheets are for completed sessions",
            code="training_session_not_completed",
        )
    rows = [
        [
            str(booking["member_name"]),
            str(booking["member_role"]),
            str(booking["status"]),
            str(booking["result"] or "-"),
            "yes" if booking["certification_id"] else "no",
        ]
        for booking in session["bookings"]
    ]
    return new_document(
        db,
        kind="training_attendance",
        title="Training Attendance Sheet",
        reference=f"session:{session_id}",
        party_name=str(session["course_title"]),
        party_lines=[str(session["course_code"])],
        issued_on=issued_on,
        meta=[
            ("Date", f"{session['starts_on']} {session['start_time']}-{session['end_time']}"),
            ("Location", str(session["location"] or "-")),
            ("Trainer", str(session["trainer"] or "-")),
            ("Capacity", str(session["capacity"])),
        ],
        sections=[
            table_section(
                "Attendees",
                ["Member", "Role", "Status", "Result", "Card granted"],
                rows,
            )
        ],
        notes=[
            "Attendance is evidence of training; certification cards are "
            "granted separately and recorded on the member's record."
        ],
    )
