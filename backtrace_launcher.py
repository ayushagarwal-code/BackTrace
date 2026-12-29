"""Standalone launcher entrypoint for BackTrace desktop packaging."""

from __future__ import annotations

import sys

from backtrace.cli import main

if __name__ == "__main__":
    if len(sys.argv) <= 1:
        sys.exit(main(["web", "--demo", "--open"]))
    sys.exit(main())
