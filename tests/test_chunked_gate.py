"""Chunked gate planning: every file exactly once, balanced, deterministic."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest


def _load() -> ModuleType:
    path = Path(__file__).resolve().parent.parent / "tools" / "chunked_gate.py"
    spec = importlib.util.spec_from_file_location("chunked_gate", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gate = _load()


def _files(tmp_path: Path, sizes: dict[str, int]) -> list[Path]:
    files = []
    for name, size in sizes.items():
        path = tmp_path / name
        path.write_bytes(b"x" * size)
        files.append(path)
    return files


def test_every_file_exactly_once(tmp_path: Path) -> None:
    files = _files(tmp_path, {f"test_{i}.py": 100 * (i + 1) for i in range(17)})
    buckets = gate.plan_chunks(files, 4)
    flattened = [path for bucket in buckets for path in bucket]
    assert sorted(flattened) == sorted(files)
    assert len(buckets) == 4


def test_balanced_by_size(tmp_path: Path) -> None:
    files = _files(tmp_path, {"test_big.py": 900, **{f"test_s{i}.py": 100 for i in range(9)}})
    buckets = gate.plan_chunks(files, 2)
    loads = sorted(sum(path.stat().st_size for path in bucket) for bucket in buckets)
    assert loads == [900, 900]


def test_deterministic(tmp_path: Path) -> None:
    files = _files(tmp_path, {f"test_{i}.py": 50 for i in range(10)})
    assert gate.plan_chunks(files, 3) == gate.plan_chunks(list(reversed(files)), 3)


def test_more_chunks_than_files(tmp_path: Path) -> None:
    files = _files(tmp_path, {"test_a.py": 10, "test_b.py": 20})
    buckets = gate.plan_chunks(files, 5)
    assert len(buckets) == 2
    assert sorted(path.name for bucket in buckets for path in bucket) == ["test_a.py", "test_b.py"]


def test_invalid_chunk_count(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        gate.plan_chunks(_files(tmp_path, {"test_a.py": 1}), 0)


def test_plan_only_and_shard_validation(capsys: pytest.CaptureFixture[str]) -> None:
    assert gate.main(["--chunks", "4", "--plan-only"]) == 0
    out = capsys.readouterr().out
    assert "chunk 1/4" in out and "chunk 4/4" in out
    with pytest.raises(SystemExit):
        gate.main(["--shard", "5/4", "--plan-only"])
    with pytest.raises(SystemExit):
        gate.main(["--shard", "nope", "--plan-only"])


def test_chunk_command_defers_coverage_floor() -> None:
    bucket = gate.test_files()[:2]
    command = gate.chunk_command(bucket, "basetemp-dir")
    assert "--cov-fail-under=0" in command
    assert "--cov-append" in command
    assert "--basetemp=basetemp-dir" in command
    assert command[-2:] == [str(path.relative_to(gate.ROOT)) for path in bucket]


def test_default_basetemp_is_on_disk(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("STANDFAST_BASETEMP", raising=False)
    assert gate.default_basetemp() == str(gate.ROOT / ".pytest-tmp")
    monkeypatch.setenv("STANDFAST_BASETEMP", "/elsewhere/on-disk")
    assert gate.default_basetemp() == "/elsewhere/on-disk"
