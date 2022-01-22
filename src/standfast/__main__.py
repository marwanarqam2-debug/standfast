"""Allow ``python -m standfast`` as an alias for the console script."""

from standfast.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
