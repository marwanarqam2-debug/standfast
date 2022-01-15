# Standfast

Standfast is a command-line system for running a scaffolding hire and
erection business: component stock, hire contracts, erection and dismantle
jobs, statutory inspections, damage and loss charges, and billing, all in
one local SQLite database.

It is built for a small yard that needs exact answers — how many boards are
actually available next Monday, which hires are overdue, what a return with
three damaged couplers costs — without a server, an account, or a network
connection. Every mutation is audited with the actor who made it, money is
handled in integer cents, and invalid input fails loudly with a typed error
and a documented exit code instead of being silently corrected.

## Install

```bash
pip install -e ".[dev]"
python -m standfast --help
```

Python 3.10 or newer is required. The runtime has no third-party
dependencies; the database is SQLite from the standard library.

## Quick start

```bash
python -m standfast --db yard.db init
python -m standfast --db yard.db --actor sam customer add --name "Acme Builders"
python -m standfast --db yard.db --actor sam component add \
    --sku TUBE-48-3M --name "Steel tube 3.0 m" --category tube \
    --stock 500 --weekly-rate 0.85 --replacement-cost 18.00
python -m standfast --db yard.db stock list
```

Add `--json` before the subcommand for machine-readable output on any
command.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | The command answered successfully |
| 1 | A negative or partial answer (not found, conflict, illegal state) |
| 2 | Unusable input or environment (validation, missing database) |

## Documentation

- [Command reference](docs/commands.md)
- [Architecture](docs/architecture.md)
- [Security](SECURITY.md)
- [Contributing](CONTRIBUTING.md)
- [Changelog](CHANGELOG.md)

## Licence

MIT. See [LICENSE](LICENSE).
