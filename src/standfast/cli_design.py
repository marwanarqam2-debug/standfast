"""CLI commands for scaffold design take-offs and saved designs.

One table drives every design kind's flags, so adding a kind is a
table row plus its calculator, not another hand-written parser and
dispatch branch. Take-offs are pure arithmetic (no database, no
actor); saving, revising and finalising are mutations and need an
actor like every other write. The disclaimer rides in every result.
"""

from __future__ import annotations

import argparse
import json
from typing import Any

from standfast.cli_args import Handler, make_dispatch
from standfast.design import LOAD_CLASSES, TIE_PATTERNS, make_spec
from standfast.design_kinds import compute_design, design_kinds
from standfast.designs import (
    compare_designs,
    design_traceability,
    finalise_design,
    get_design,
    list_designs,
    revise_design,
    save_design,
)
from standfast.errors import ValidationError
from standfast.takeoff import takeoff

#: kind -> (subcommand, [(flag, dest, required, type, default, choices)])
#: Dimensions stay decimal text so they parse exactly in the domain.
_KIND_FLAGS: dict[str, tuple[str, list[tuple[str, str, bool, type, Any, list[str] | None]]]] = {
    "facade": (
        "takeoff",
        [
            ("--facade-length", "facade_length_m", True, str, None, None),
            ("--height", "height_m", True, str, None, None),
            ("--bay-length", "bay_length_m", False, str, "2.0", None),
            ("--lift-height", "lift_height_m", False, str, "2.0", None),
            ("--width", "width_m", False, str, "1.2", None),
            ("--boarded-lifts", "boarded_lifts", False, int, None, None),
            ("--load-class", "load_class", False, str, "medium", list(LOAD_CLASSES)),
            (
                "--tie-pattern",
                "tie_pattern",
                False,
                str,
                "alternate_bay_alternate_lift",
                list(TIE_PATTERNS),
            ),
        ],
    ),
    "birdcage": (
        "birdcage",
        [
            ("--length", "length_m", True, str, None, None),
            ("--width", "width_m", True, str, None, None),
            ("--height", "height_m", True, str, None, None),
            ("--bay-length", "bay_length_m", False, str, "2.0", None),
            ("--lift-height", "lift_height_m", False, str, "2.0", None),
            ("--boarded-lifts", "boarded", False, int, None, None),
            ("--load-class", "load_class_name", False, str, "light", list(LOAD_CLASSES)),
        ],
    ),
    "stair_tower": (
        "stair-tower",
        [
            ("--height", "height_m", True, str, None, None),
            ("--length", "length_m", False, str, "2.5", None),
            ("--width", "width_m", False, str, "1.5", None),
            ("--lift-height", "lift_height_m", False, str, "2.0", None),
            ("--flights-per-lift", "flights_per_lift", False, int, 1, None),
        ],
    ),
    "loading_bay": (
        "loading-bay",
        [
            ("--width", "width_m", True, str, None, None),
            ("--depth", "depth_m", True, str, None, None),
            ("--height", "height_m", True, str, None, None),
            ("--lift-height", "lift_height_m", False, str, "2.0", None),
            ("--load-class", "load_class_name", False, str, "heavy", list(LOAD_CLASSES)),
            ("--gates", "gates", False, int, 1, None),
        ],
    ),
    "cantilever": (
        "cantilever",
        [
            ("--projection", "projection_m", True, str, None, None),
            ("--width", "width_m", True, str, None, None),
            ("--back-span", "back_span_m", False, str, "3.0", None),
            ("--load-class", "load_class_name", False, str, "medium", list(LOAD_CLASSES)),
            ("--needles", "needles", False, int, None, None),
        ],
    ),
    "temporary_roof": (
        "temporary-roof",
        [
            ("--span", "span_m", True, str, None, None),
            ("--length", "length_m", True, str, None, None),
            ("--pitch", "pitch_degrees", False, str, "15", None),
            ("--eaves-height", "eaves_height_m", False, str, "6", None),
            ("--bay-length", "bay_length_m", False, str, "2.0", None),
            ("--sheeting", "sheeting", False, str, "corrugated", ["corrugated", "tarpaulin"]),
        ],
    ),
    "propping": (
        "propping",
        [
            ("--length", "length_m", True, str, None, None),
            ("--width", "width_m", True, str, None, None),
            ("--height", "height_m", True, str, None, None),
            ("--imposed-load", "imposed_load_kg_per_m2", True, str, None, None),
            ("--prop-capacity", "prop_capacity_kg", False, str, "2000", None),
            ("--max-spacing", "max_spacing_m", False, str, "1.8", None),
        ],
    ),
    "chimney_saddle": (
        "chimney-saddle",
        [
            ("--chimney-width", "chimney_width_m", True, str, None, None),
            ("--chimney-depth", "chimney_depth_m", True, str, None, None),
            ("--platform-width", "platform_width_m", False, str, "0.9", None),
            ("--roof-pitch", "roof_pitch_degrees", False, str, "35", None),
            ("--height-above-roof", "height_above_roof_m", False, str, "1.5", None),
        ],
    ),
}

_SUBCOMMAND_KIND = {subcommand: kind for kind, (subcommand, _) in _KIND_FLAGS.items()}


def _spec_from_args(kind: str, args: argparse.Namespace) -> dict[str, Any]:
    _, flags = _KIND_FLAGS[kind]
    return {
        dest: getattr(args, dest)
        for _, dest, _, _, _, _ in flags
        if getattr(args, dest) is not None
    }


def _spec_json(raw: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValidationError(
            f"--spec-json is not valid JSON: {exc}", code="spec_json_invalid"
        ) from None
    if not isinstance(parsed, dict):
        raise ValidationError("--spec-json must be a JSON object", code="spec_json_invalid")
    return parsed


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    design = sub.add_parser(
        "design", help="scaffold design take-offs and saved designs (estimating aid)"
    ).add_subparsers(dest="subcommand", required=True)
    design.add_parser("kinds", help="list design kinds and their spec fields")
    for kind, (subcommand, flags) in _KIND_FLAGS.items():
        cmd = design.add_parser(subcommand, help=f"{kind} take-off from dimensions")
        for flag, dest, required, flag_type, default, choices in flags:
            cmd.add_argument(
                flag,
                dest=dest,
                required=required,
                type=flag_type,
                default=default,
                choices=choices,
                help=f"{dest.replace('_', ' ')}",
            )
    save = design.add_parser("save", help="compute and save a design")
    save.add_argument("--name", required=True)
    save.add_argument("--kind", required=True, choices=sorted(_KIND_FLAGS))
    save.add_argument("--spec-json", required=True, help="spec fields as a JSON object")
    save.add_argument("--customer-id", type=int)
    save.add_argument("--site-id", type=int)
    save.add_argument("--notes")
    listing = design.add_parser("list", help="list saved designs")
    listing.add_argument("--status", choices=["draft", "final", "superseded"])
    listing.add_argument("--kind", choices=sorted(_KIND_FLAGS))
    listing.add_argument("--customer-id", type=int)
    show = design.add_parser("show", help="show a saved design with spec and result")
    show.add_argument("design_id", type=int)
    revise = design.add_parser("revise", help="revise a draft design (supersedes it)")
    revise.add_argument("design_id", type=int)
    revise.add_argument("--spec-json", required=True)
    revise.add_argument("--name")
    finalise = design.add_parser("finalise", help="lock a draft design as final")
    finalise.add_argument("design_id", type=int)
    compare = design.add_parser("compare", help="diff two saved designs")
    compare.add_argument("left_id", type=int)
    compare.add_argument("right_id", type=int)
    trace = design.add_parser("trace", help="design -> quotes -> hires traceability")
    trace.add_argument("design_id", type=int)


def _takeoff(subcommand: str) -> Handler:
    def run(db: Any, args: Any, actor: Any) -> Any:
        del db, actor  # take-offs are pure arithmetic
        kind = _SUBCOMMAND_KIND[subcommand]
        spec = _spec_from_args(kind, args)
        if kind == "facade":
            # The facade take-off keeps its long-standing flat shape;
            # saved designs store the unified variant shape.
            return takeoff(make_spec(**spec)).as_dict()
        return compute_design(kind, spec).as_dict()

    return run


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    **{("design", sub): _takeoff(sub) for sub in _SUBCOMMAND_KIND},
    ("design", "kinds"): lambda db, args, actor: design_kinds(),
    ("design", "save"): lambda db, args, actor: save_design(
        db,
        actor=actor(args),
        name=args.name,
        kind=args.kind,
        spec=_spec_json(args.spec_json),
        customer_id=args.customer_id,
        site_id=args.site_id,
        notes=args.notes,
    ),
    ("design", "list"): lambda db, args, actor: list_designs(
        db, status=args.status, kind=args.kind, customer_id=args.customer_id
    ),
    ("design", "show"): lambda db, args, actor: get_design(db, args.design_id),
    ("design", "revise"): lambda db, args, actor: revise_design(
        db,
        actor=actor(args),
        design_id=args.design_id,
        spec=_spec_json(args.spec_json),
        name=args.name,
    ),
    ("design", "finalise"): lambda db, args, actor: finalise_design(
        db, actor=actor(args), design_id=args.design_id
    ),
    ("design", "compare"): lambda db, args, actor: compare_designs(db, args.left_id, args.right_id),
    ("design", "trace"): lambda db, args, actor: design_traceability(db, args.design_id),
}

dispatch = make_dispatch(_HANDLERS)
