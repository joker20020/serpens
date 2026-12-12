"""Compatibility entry point for the Python-only Serpens starter."""

import sys

from serpens.scaffold import main


if __name__ == "__main__":
    raise SystemExit(main(["--template", "vanilla", *sys.argv[1:]]))
