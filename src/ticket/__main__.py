"""Module entrypoint for `python -m ticket`."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
