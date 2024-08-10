"""Duplication gate: duplicated code blocks and function bodies.

Measures two things over ``src/standfast``:

* normalized 6-line blocks (shingles) appearing in more than one
  file, as a share of all shingles;
* exact duplicated function bodies (AST-identical) across files.

Ceilings are ratchets: they only ever move down, in the commit that
removes the duplication. Run directly (``python tools/duplication.py``)
or through the test suite; exit 1 when a ceiling is exceeded.
"""

from __future__ import annotations

import ast
import collections
import hashlib
import pathlib
import re
import sys

MAX_DUPLICATED_SHINGLE_SHARE = 0.0020  # 0.20%, measured 0.158% in round 32
MAX_DUPLICATED_FUNCTION_BODIES = 0  # last duplicate deleted in round 13


def measure(root: pathlib.Path) -> dict[str, object]:
    files = sorted(root.rglob("*.py"))
    shingles: dict[str, set[str]] = collections.defaultdict(set)
    total_shingles = 0
    functions: dict[str, list[str]] = collections.defaultdict(list)
    for path in files:
        relative = str(path.relative_to(root))
        text = path.read_text(encoding="utf-8")
        lines = []
        for line in text.splitlines():
            normalized = re.sub(r"\s+", " ", line.strip())
            if normalized and not normalized.startswith("#"):
                lines.append(normalized)
        for index in range(len(lines) - 5):
            block = "\n".join(lines[index : index + 6])
            if len(block) < 120:
                continue
            total_shingles += 1
            shingles[hashlib.sha256(block.encode()).hexdigest()].add(relative)
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.end_lineno
                and node.end_lineno - node.lineno >= 3
            ):
                body = ast.dump(ast.Module(body=node.body, type_ignores=[]))
                digest = hashlib.sha256(body.encode()).hexdigest()
                functions[digest].append(f"{relative}:{node.name}")
    duplicated_groups = sum(1 for owners in shingles.values() if len(owners) > 1)
    duplicated_bodies = {
        digest: owners
        for digest, owners in functions.items()
        if len({owner.split(":")[0] for owner in owners}) > 1
    }
    return {
        "files": len(files),
        "shingles": total_shingles,
        "duplicated_shingle_groups": duplicated_groups,
        "duplicated_shingle_share": duplicated_groups / max(total_shingles, 1),
        "duplicated_function_bodies": len(duplicated_bodies),
        "duplicated_functions": sorted(duplicated_bodies.values()),
    }


def main() -> int:
    root = pathlib.Path(__file__).resolve().parent.parent / "src" / "standfast"
    report = measure(root)
    share = float(report["duplicated_shingle_share"])  # type: ignore[arg-type]
    bodies = int(report["duplicated_function_bodies"])  # type: ignore[arg-type]
    print(
        f"files={report['files']} shingles={report['shingles']} "
        f"duplicated_groups={report['duplicated_shingle_groups']} "
        f"share={share:.2%} (ceiling {MAX_DUPLICATED_SHINGLE_SHARE:.2%}) "
        f"duplicated_bodies={bodies} (ceiling {MAX_DUPLICATED_FUNCTION_BODIES})"
    )
    for owners in report["duplicated_functions"]:  # type: ignore[union-attr]
        print(" ", ", ".join(owners))
    if share > MAX_DUPLICATED_SHINGLE_SHARE or bodies > MAX_DUPLICATED_FUNCTION_BODIES:
        print("duplication ceiling exceeded", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
