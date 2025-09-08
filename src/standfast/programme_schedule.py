"""Programme dependencies, critical path and slippage.

Dependencies are finish-to-start with an optional lag: a phase
cannot start until each predecessor finishes, plus lag days.
Adding an edge that would close a cycle is refused -- the graph
is a DAG by construction, so the critical path always exists.
The path computation is exact calendar arithmetic: earliest
start is the later of the planned start and every predecessor's
earliest finish + 1 + lag; latest dates come from a backward
pass anchored at the earliest project finish; total float is
latest minus earliest start, and zero-float phases are critical.
Cancelled phases leave the graph entirely.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.errors import ConflictError, ValidationError
from standfast.programmes import LIVE_PROGRAMME_STATUSES, phase_row, programme_row
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_actor, require_non_negative_int, require_status


def _edges(db: Database, programme_id: int) -> list[Row]:
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT d.phase_id, d.depends_on_phase_id, d.lag_days"
            " FROM programme_phase_dependencies d"
            " JOIN programme_phases ph ON ph.id = d.phase_id"
            " WHERE ph.programme_id = ?",
            (programme_id,),
        )


def _reaches(edges: list[Row], start: int, target: int) -> bool:
    """True when following depends-on edges from start reaches target."""
    successors: dict[int, list[int]] = {}
    for edge in edges:
        successors.setdefault(int(edge["depends_on_phase_id"]), []).append(int(edge["phase_id"]))
    seen: set[int] = set()
    stack = [start]
    while stack:
        node = stack.pop()
        if node == target:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack.extend(successors.get(node, []))
    return False


def add_dependency(
    db: Database,
    *,
    actor: str,
    phase_id: int,
    depends_on_phase_id: int,
    lag_days: int = 0,
) -> Row:
    """Add a finish-to-start dependency, refusing cycles."""
    actor = require_actor(actor)
    require_non_negative_int(lag_days, field="lag days")
    if phase_id == depends_on_phase_id:
        raise ValidationError("a phase cannot depend on itself", code="programme_dependency_cycle")
    with db.transaction() as conn:
        phase = phase_row(conn, phase_id)
        predecessor = phase_row(conn, depends_on_phase_id)
        if int(phase["programme_id"]) != int(predecessor["programme_id"]):
            raise ValidationError(
                "dependencies stay inside one programme",
                code="programme_dependency_cross_programme",
            )
        programme = programme_row(conn, int(phase["programme_id"]))
        require_status(
            programme,
            LIVE_PROGRAMME_STATUSES,
            f"programme {programme['reference']} is {programme['status']}; phases are frozen",
            code="programme_transition_invalid",
        )
        existing = fetch_all(
            conn,
            "SELECT d.phase_id, d.depends_on_phase_id, d.lag_days"
            " FROM programme_phase_dependencies d"
            " JOIN programme_phases ph ON ph.id = d.phase_id"
            " WHERE ph.programme_id = ?",
            (int(phase["programme_id"]),),
        )
        if any(
            int(edge["phase_id"]) == phase_id
            and int(edge["depends_on_phase_id"]) == depends_on_phase_id
            for edge in existing
        ):
            raise ConflictError(
                "that dependency already exists", code="programme_dependency_duplicate"
            )
        if _reaches(existing, phase_id, depends_on_phase_id):
            raise ConflictError(
                "that dependency would close a cycle; programmes are acyclic",
                code="programme_dependency_cycle",
            )
        conn.execute(
            "INSERT INTO programme_phase_dependencies"
            " (phase_id, depends_on_phase_id, lag_days) VALUES (?, ?, ?)",
            (phase_id, depends_on_phase_id, lag_days),
        )
        db.audit(
            conn,
            actor,
            "programme.dependency_add",
            "programme",
            int(phase["programme_id"]),
            {
                "phase_id": phase_id,
                "depends_on_phase_id": depends_on_phase_id,
                "lag_days": lag_days,
            },
        )
        return phase_row(conn, phase_id)


def remove_dependency(db: Database, *, actor: str, phase_id: int, depends_on_phase_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        phase = phase_row(conn, phase_id)
        cursor = conn.execute(
            "DELETE FROM programme_phase_dependencies"
            " WHERE phase_id = ? AND depends_on_phase_id = ?",
            (phase_id, depends_on_phase_id),
        )
        if not cursor.rowcount:
            raise ValidationError(
                "that dependency does not exist", code="programme_dependency_not_found"
            )
        db.audit(
            conn,
            actor,
            "programme.dependency_remove",
            "programme",
            int(phase["programme_id"]),
            {"phase_id": phase_id, "depends_on_phase_id": depends_on_phase_id},
        )
        return phase_row(conn, phase_id)


def critical_path(db: Database, programme_id: int) -> Row:
    """Earliest/latest dates, float and the critical chain, exact."""
    with db.read() as conn:
        programme = programme_row(conn, programme_id)
        phases = fetch_all(
            conn,
            "SELECT * FROM programme_phases WHERE programme_id = ?"
            " AND status != 'cancelled' ORDER BY id",
            (programme_id,),
        )
    edges = _edges(db, programme_id)
    live = {int(phase["id"]) for phase in phases}
    predecessors: dict[int, list[tuple[int, int]]] = {phase_id: [] for phase_id in live}
    successors: dict[int, list[tuple[int, int]]] = {phase_id: [] for phase_id in live}
    for edge in edges:
        phase_id = int(edge["phase_id"])
        depends_on = int(edge["depends_on_phase_id"])
        if phase_id in live and depends_on in live:
            predecessors[phase_id].append((depends_on, int(edge["lag_days"])))
            successors[depends_on].append((phase_id, int(edge["lag_days"])))
    by_id = {int(phase["id"]): phase for phase in phases}
    # Kahn topological order; the graph is acyclic by construction.
    indegree = {phase_id: len(predecessors[phase_id]) for phase_id in live}
    queue = sorted(phase_id for phase_id in live if indegree[phase_id] == 0)
    order: list[int] = []
    while queue:
        node = queue.pop(0)
        order.append(node)
        for successor, _lag in successors[node]:
            indegree[successor] -= 1
            if indegree[successor] == 0:
                queue.append(successor)
                queue.sort()
    earliest_start: dict[int, date] = {}
    earliest_finish: dict[int, date] = {}
    for phase_id in order:
        planned = date.fromisoformat(str(by_id[phase_id]["planned_start_on"]))
        start = planned
        for predecessor, lag in predecessors[phase_id]:
            candidate = earliest_finish[predecessor] + timedelta(days=1 + lag)
            start = max(start, candidate)
        earliest_start[phase_id] = start
        earliest_finish[phase_id] = start + timedelta(
            days=int(by_id[phase_id]["duration_days"]) - 1
        )
    project_finish = max(earliest_finish.values()) if earliest_finish else None
    latest_finish: dict[int, date] = {}
    latest_start: dict[int, date] = {}
    for phase_id in reversed(order):
        if successors[phase_id]:
            finish = min(
                latest_start[successor] - timedelta(days=1 + lag)
                for successor, lag in successors[phase_id]
            )
        else:
            finish = project_finish or earliest_finish[phase_id]
        latest_finish[phase_id] = finish
        latest_start[phase_id] = finish - timedelta(days=int(by_id[phase_id]["duration_days"]) - 1)
    rows: list[Row] = []
    for phase_id in order:
        float_days = (latest_start[phase_id] - earliest_start[phase_id]).days
        rows.append(
            {
                "phase_id": phase_id,
                "name": by_id[phase_id]["name"],
                "status": by_id[phase_id]["status"],
                "planned_start_on": by_id[phase_id]["planned_start_on"],
                "planned_end_on": by_id[phase_id]["planned_end_on"],
                "earliest_start_on": earliest_start[phase_id].isoformat(),
                "earliest_finish_on": earliest_finish[phase_id].isoformat(),
                "latest_start_on": latest_start[phase_id].isoformat(),
                "latest_finish_on": latest_finish[phase_id].isoformat(),
                "float_days": float_days,
                "critical": float_days == 0,
            }
        )
    target = date.fromisoformat(str(programme["target_end_on"]))
    return {
        "programme_id": programme_id,
        "reference": programme["reference"],
        "target_end_on": programme["target_end_on"],
        "earliest_finish_on": project_finish.isoformat() if project_finish else None,
        "slack_to_target_days": (target - project_finish).days if project_finish else None,
        "phases": rows,
        "critical_phase_ids": [row["phase_id"] for row in rows if row["critical"]],
    }


def slippage_report(db: Database, *, as_of: date) -> Row:
    """Forecast finish vs target for every live programme, exact days.

    A started phase forecasts its planned end shifted by its
    start delay; an unstarted phase whose planned start has
    passed forecasts from today; a completed phase is its
    actual end. Programme forecast is the latest phase forecast;
    slippage is forecast minus target, signed (negative is
    ahead). Programmes with no live phases forecast ``None``,
    never a fake date.
    """
    with db.read() as conn:
        programmes = fetch_all(
            conn,
            "SELECT p.*, c.name AS customer_name FROM programmes p"
            " JOIN customers c ON c.id = p.customer_id"
            " WHERE p.status IN ('draft', 'active') ORDER BY p.target_end_on, p.id",
        )
        phases = fetch_all(
            conn,
            "SELECT * FROM programme_phases WHERE status != 'cancelled' ORDER BY id",
        )
    by_programme: dict[int, list[Row]] = {}
    for phase in phases:
        by_programme.setdefault(int(phase["programme_id"]), []).append(phase)
    rows: list[Row] = []
    for programme in programmes:
        forecasts: list[date] = []
        late: list[Row] = []
        for phase in by_programme.get(int(programme["id"]), []):
            planned_start = date.fromisoformat(str(phase["planned_start_on"]))
            planned_end = date.fromisoformat(str(phase["planned_end_on"]))
            if phase["status"] == "completed":
                forecasts.append(date.fromisoformat(str(phase["actual_end_on"])))
                continue
            if phase["actual_start_on"]:
                delay = (date.fromisoformat(str(phase["actual_start_on"])) - planned_start).days
                forecast = planned_end + timedelta(days=max(delay, 0))
            elif planned_start < as_of:
                forecast = as_of + timedelta(days=int(phase["duration_days"]) - 1)
            else:
                forecast = planned_end
            forecasts.append(forecast)
            if planned_end < as_of:
                late.append(
                    {
                        "phase_id": int(phase["id"]),
                        "name": phase["name"],
                        "planned_end_on": phase["planned_end_on"],
                        "days_late": (as_of - planned_end).days,
                        "forecast_end_on": forecast.isoformat(),
                    }
                )
        forecast_finish = max(forecasts) if forecasts else None
        target = date.fromisoformat(str(programme["target_end_on"]))
        rows.append(
            {
                "programme_id": int(programme["id"]),
                "reference": programme["reference"],
                "title": programme["title"],
                "customer_name": programme["customer_name"],
                "status": programme["status"],
                "target_end_on": programme["target_end_on"],
                "forecast_finish_on": (forecast_finish.isoformat() if forecast_finish else None),
                "slippage_days": ((forecast_finish - target).days if forecast_finish else None),
                "late_phases": late,
            }
        )
    return {"as_of": as_of.isoformat(), "programmes": rows}


def programme_timeline(db: Database, *, as_of: date) -> Row:
    """Live phases grouped by site, with lateness stated per phase."""
    with db.read() as conn:
        phases = fetch_all(
            conn,
            "SELECT ph.*, p.reference AS programme_reference,"
            " p.title AS programme_title, c.name AS customer_name,"
            " s.name AS site_name FROM programme_phases ph"
            " JOIN programmes p ON p.id = ph.programme_id"
            " JOIN customers c ON c.id = p.customer_id"
            " LEFT JOIN sites s ON s.id = ph.site_id"
            " WHERE p.status IN ('draft', 'active')"
            " AND ph.status IN ('planned', 'in_progress')"
            " ORDER BY ph.planned_start_on, ph.id",
        )
    sites: dict[str, list[Row]] = {}
    for phase in phases:
        planned_end = date.fromisoformat(str(phase["planned_end_on"]))
        entry = {
            "phase_id": int(phase["id"]),
            "phase_name": phase["name"],
            "programme_reference": phase["programme_reference"],
            "programme_title": phase["programme_title"],
            "customer_name": phase["customer_name"],
            "planned_start_on": phase["planned_start_on"],
            "planned_end_on": phase["planned_end_on"],
            "status": phase["status"],
            "days_late": max((as_of - planned_end).days, 0),
        }
        sites.setdefault(str(phase["site_name"] or "No site"), []).append(entry)
    return {
        "as_of": as_of.isoformat(),
        "sites": [
            {"site_name": name, "phases": entries} for name, entries in sorted(sites.items())
        ],
    }
