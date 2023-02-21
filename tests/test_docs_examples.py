"""Docs examples must parse against the real CLI parser.

Every ``standfast ...`` command shown in README and docs/ is
extracted from its fenced block, line continuations joined, and fed
to ``build_parser``. A renamed flag or subcommand therefore breaks
the test suite, not a reader following the documentation. Examples
are parsed, not executed: many need seeded state, and execution
coverage lives in the CLI behaviour tests.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path

from standfast.cli import build_parser

ROOT = Path(__file__).resolve().parent.parent


def _examples() -> list[tuple[str, list[str]]]:
    found: list[tuple[str, list[str]]] = []
    paths = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
    for path in paths:
        text = path.read_text(encoding="utf-8")
        for block in re.findall(r"```(?:bash|sh|console)?\n(.*?)```", text, re.S):
            joined = block.replace("\\\n", " ")
            for raw_line in joined.splitlines():
                line = raw_line.strip().split("#")[0].strip()
                if not (line.startswith("standfast ") or line.startswith("python -m standfast ")):
                    continue
                if "[--" in line:  # usage synopsis, not an example
                    continue
                parts = shlex.split(line)
                argv = parts[parts.index("standfast") + 1 :]
                argv = [re.sub(r"<[^>]+>", "1", arg) for arg in argv]
                if argv and "--help" not in argv:
                    found.append((f"{path.name}: {line}", argv))
    return found


def test_docs_examples_exist() -> None:
    # Guard against the extractor silently matching nothing.
    assert len(_examples()) >= 100


def test_every_docs_example_parses(capsys) -> None:  # type: ignore[no-untyped-def]
    parser = build_parser()
    failures: list[str] = []
    for label, argv in _examples():
        try:
            parser.parse_args(argv)
        except SystemExit:
            failures.append(label)
    capsys.readouterr()  # swallow argparse usage text
    assert failures == [], "docs examples that no longer parse:\n" + "\n".join(failures)
