"""Backward-compatible entry point for the relocated pipeline console.

New code should import :mod:`football_kg.console` or run
``python -m football_kg.console``.
"""

from football_kg.console.app import *  # noqa: F403
from football_kg.console.app import main


if __name__ == "__main__":
    main()
