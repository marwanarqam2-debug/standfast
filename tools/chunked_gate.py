#!/usr/bin/env python3
"""Run the full test suite in balanced chunks with combined coverage.

The monolithic gate (990+ tests) takes over an hour under shared-machine
load and has been lost twice to timeouts/restarts, restarting from zero
each time. Chunking by test file keeps every chunk well under any
execution timeout while still running every test exactly once: coverage
data is appended chunk to chunk and combined for one floor check at
the end, so the gate means exactly what the monolithic run meant.

Usage:
    python tools/chunked_gate.py [--chunks N] [--plan-only]
    python tools/chunked_gate.py --shard I/N   # one CI shard, no floor

Chunks are balanced by test-file size (a decent proxy for runtime in
this suite, where most cost is per-test database setup) using greedy
longest-processing-time assignment, deterministic for a given tree.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"


def default_basetemp() -> str:
    """Pytest basetemp on disk, never the small tmpfs at /tmp.

    Two gates died with ENOSPC when the operator omitted
    ``--basetemp`` and pytest fell back to /tmp. The default now
    lives under the repo root (gitignored); ``STANDFAST_BASETEMP``
    or an explicit flag still wins.
    """
    return os.environ.get("STANDFAST_BASETEMP") or str(ROOT / ".pytest-tmp")


def plan_chunks(files: list[Path], chunks: int) -> list[list[Path]]:
    """Assign files to ``chunks`` buckets, largest first, lightest bucket wins.

    Deterministic: ties break by path, then by bucket index. Every file
    lands in exactly one bucket; empty buckets are dropped.
    """
    if chunks < 1:
        raise ValueError("chunks must be at least 1")
    buckets: list[list[Path]] = [[] for _ in range(chunks)]
    loads = [0] * chunks
    for path in sorted(files, key=lambda p: (-p.stat().st_size, p.name)):
        index = min(range(chunks), key=lambda i: (loads[i], i))
        buckets[index].append(path)
        loads[index] += path.stat().st_size
    return [sorted(bucket) for bucket in buckets if bucket]


def test_files() -> list[Path]:
    return sorted(TESTS.glob("test_*.py"))


def chunk_command(bucket: list[Path], basetemp: str | None) -> list[str]:
    """Pytest argv for one chunk.

    ``--cov-fail-under=0`` is essential: pyproject's coverage floor
    applies to the whole suite, and a single chunk legitimately
    covers only part of it. The floor is enforced once, on the
    combined data, by the final ``coverage report``.
    """
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "--cov=standfast",
        "--cov-append",
        "--cov-report=",
        "--cov-fail-under=0",
    ]
    if basetemp:
        command.append(f"--basetemp={basetemp}")
    command += [str(path.relative_to(ROOT)) for path in bucket]
    return command


def _run(command: list[str], env: dict[str, str]) -> int:
    print("+", " ".join(command), flush=True)
    # Fixed argv built above from sys.executable and repo test paths only.
    return subprocess.run(command, cwd=ROOT, env=env, check=False).returncode  # noqa: S603


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chunks", type=int, default=4, help="number of chunks (default 4)")
    parser.add_argument("--plan-only", action="store_true", help="print the plan and exit")
    parser.add_argument(
        "--shard",
        help="run only shard I of N (1-based, for CI matrix); skips the coverage floor",
    )
    parser.add_argument(
        "--basetemp",
        default=default_basetemp(),
        help="pytest basetemp directory (default: .pytest-tmp on disk, not tmpfs)",
    )
    args = parser.parse_args(argv)

    shard_index: int | None = None
    chunk_count = args.chunks
    if args.shard:
        try:
            index_text, total_text = args.shard.split("/", 1)
            shard_index, chunk_count = int(index_text), int(total_text)
        except ValueError:
            parser.error("--shard must look like I/N, e.g. 2/4")
        if not 1 <= shard_index <= chunk_count:
            parser.error("--shard index must be within 1..N")

    buckets = plan_chunks(test_files(), chunk_count)
    for number, bucket in enumerate(buckets, start=1):
        total = sum(path.stat().st_size for path in bucket)
        print(f"chunk {number}/{len(buckets)}: {len(bucket)} files, {total} bytes")
        for path in bucket:
            print(f"  {path.relative_to(ROOT)}")
    if args.plan_only:
        return 0

    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src")
    env["COVERAGE_FILE"] = str(ROOT / ".coverage.chunked")
    if shard_index is None:
        # A full gate starts from empty coverage data; appending to a
        # previous run's file would let stale coverage mask gaps.
        (ROOT / ".coverage.chunked").unlink(missing_ok=True)
    selected = buckets if shard_index is None else [buckets[shard_index - 1]]
    for number, bucket in enumerate(selected, start=1):
        command = chunk_command(bucket, args.basetemp)
        print(f"--- chunk {number}/{len(selected)} ---", flush=True)
        code = _run(command, env)
        if code != 0:
            print(f"chunk {number} failed with exit {code}", file=sys.stderr)
            return code
    if shard_index is not None:
        return 0
    # One combined report enforces the floor from pyproject (fail_under).
    return _run([sys.executable, "-m", "coverage", "report"], env)


if __name__ == "__main__":
    raise SystemExit(main())
