"""CLI commands for scaffold design take-offs and saved designs.

One table drives every design kind's flags, so adding a kind is a
table row plus its calculator, not another hand-written parser and
dispatch branch. Take-offs are pure arithmetic (no database, no
actor); saving, revising and finalising are mutations and need an
actor like every other write. The disclaimer rides in every result.
"""

from __future__ import annotations

from typing import Any

from standfast.cli_args import CommandSpec, Handler, bind, cli_module, id_arg, int_arg, text_arg
from standfast.design import LOAD_CLASSES, TIE_PATTERNS, make_spec
from standfast.design_kinds import compute_design, design_kinds
from standfast.design_templates import (
    archive_template,
    create_template,
    get_template,
    instantiate_template,
    list_templates,
    template_usage,
)
from standfast.designs import (
    compare_designs,
    design_traceability,
    finalise_design,
    get_design,
    list_designs,
    parse_spec_json,
    revise_design,
    save_design,
)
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


def _spec_from_args(kind: str, args: Any) -> dict[str, Any]:
    _, flags = _KIND_FLAGS[kind]
    return {
        dest: getattr(args, dest)
        for _, dest, _, _, _, _ in flags
        if getattr(args, dest) is not None
    }


def _kind_commands() -> tuple[CommandSpec, ...]:
    commands: list[CommandSpec] = [("kinds", "list design kinds and their spec fields", ())]
    for kind, (subcommand, flags) in _KIND_FLAGS.items():
        commands.append(
            (
                subcommand,
                f"{kind} take-off from dimensions",
                tuple(
                    (
                        flag,
                        {
                            "dest": dest,
                            "required": required,
                            "type": flag_type,
                            "default": default,
                            "choices": choices,
                            "help": dest.replace("_", " "),
                        },
                    )
                    for flag, dest, required, flag_type, default, choices in flags
                ),
            )
        )
    return tuple(commands)


_COMMANDS: tuple[CommandSpec, ...] = (
    *_kind_commands(),
    (
        "save",
        "compute and save a design",
        (
            text_arg("--name", required=True),
            ("--kind", {"required": True, "choices": sorted(_KIND_FLAGS)}),
            ("--spec-json", {"required": True, "help": "spec fields as a JSON object"}),
            int_arg("--customer-id"),
            int_arg("--site-id"),
            text_arg("--notes"),
        ),
    ),
    (
        "list",
        "list saved designs",
        (
            ("--status", {"choices": ["draft", "final", "superseded"]}),
            ("--kind", {"choices": sorted(_KIND_FLAGS)}),
            int_arg("--customer-id"),
        ),
    ),
    ("show", "show a saved design with spec and result", (id_arg("design_id"),)),
    (
        "revise",
        "revise a draft design (supersedes it)",
        (id_arg("design_id"), ("--spec-json", {"required": True}), text_arg("--name")),
    ),
    ("finalise", "lock a draft design as final", (id_arg("design_id"),)),
    ("compare", "diff two saved designs", (id_arg("left_id"), id_arg("right_id"))),
    ("trace", "design -> quotes -> hires traceability", (id_arg("design_id"),)),
    (
        "template-add",
        "make a library template from a finalised design",
        (id_arg("design_id"), text_arg("--name", required=True), text_arg("--notes")),
    ),
    (
        "template-list",
        "list design library templates",
        (
            ("--status", {"choices": ["active", "archived"]}),
            ("--kind", {"choices": sorted(_KIND_FLAGS)}),
        ),
    ),
    ("template-show", "show a template with its uses", (id_arg("template_id"),)),
    (
        "template-instantiate",
        "save a new draft design from a template plus overrides",
        (
            id_arg("template_id"),
            text_arg("--name", required=True),
            ("--overrides-json", {"help": "parameter overrides as a JSON object"}),
            int_arg("--customer-id"),
            int_arg("--site-id"),
            text_arg("--notes"),
        ),
    ),
    ("template-archive", "archive a library template", (id_arg("template_id"),)),
    ("template-usage", "template usage statistics, never-used named", ()),
)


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
    ("design", "kinds"): bind(design_kinds, pass_db=False),
    ("design", "save"): bind(
        save_design, rename={"spec": "spec_json"}, transforms={"spec": parse_spec_json}
    ),
    ("design", "list"): bind(list_designs),
    ("design", "show"): bind(get_design),
    ("design", "revise"): bind(
        revise_design, rename={"spec": "spec_json"}, transforms={"spec": parse_spec_json}
    ),
    ("design", "finalise"): bind(finalise_design),
    ("design", "compare"): bind(compare_designs),
    ("design", "trace"): bind(design_traceability),
    ("design", "template-add"): bind(create_template),
    ("design", "template-list"): bind(list_templates),
    ("design", "template-show"): bind(get_template),
    ("design", "template-instantiate"): bind(
        instantiate_template,
        rename={"overrides": "overrides_json"},
        transforms={"overrides": lambda raw: parse_spec_json(raw) if raw else {}},
    ),
    ("design", "template-archive"): bind(archive_template),
    ("design", "template-usage"): bind(template_usage),
}

register, register_reports, dispatch = cli_module(
    groups=(
        (
            "design",
            "scaffold design take-offs and saved designs (estimating aid)",
            _COMMANDS,
        ),
    ),
    reports=(),
    handlers=_HANDLERS,
)
