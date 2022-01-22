# Contributing

## Setup

```bash
pip install -e ".[dev]"
pytest
```

Python 3.10 or newer. The runtime has no third-party dependencies;
development tools (pytest, ruff, mypy, pip-audit) are pinned in `uv.lock`.

## The gate

Every change must pass, with exit codes checked directly:

```bash
ruff check .
ruff format --check .
mypy src/standfast
pytest --cov=standfast
```

Coverage has a floor in `pyproject.toml`; raise it as tests land, never
lower it to make a change pass.

## House rules

- Rules live in the service layer; the CLI only parses and formats.
- Invalid input fails loudly with a typed error. Never clamp, default,
  round or skip.
- Money is integer cents. Dates are ISO `YYYY-MM-DD`.
- Every mutation is audited with its actor, in the same transaction.
- Migrations are append-only: add the next number, never edit a shipped
  one.
- Tests assert outcomes — exact values, error codes, exit codes — not
  structure. Seed through the domain services, not raw inserts, unless
  the domain cannot express the state (say why at the call site).
- One logical change per commit, conventional-commit prefixes
  (`feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `chore:`).
