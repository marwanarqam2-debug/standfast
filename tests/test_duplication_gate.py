"""Duplication ceilings: shingle share and duplicated function bodies."""

from __future__ import annotations

import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load_gate():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("duplication", ROOT / "tools" / "duplication.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_duplication_within_ceilings() -> None:
    gate = _load_gate()
    report = gate.measure(ROOT / "src" / "standfast")
    assert report["duplicated_shingle_share"] <= gate.MAX_DUPLICATED_SHINGLE_SHARE
    assert report["duplicated_function_bodies"] <= gate.MAX_DUPLICATED_FUNCTION_BODIES
    assert report["files"] >= 100
