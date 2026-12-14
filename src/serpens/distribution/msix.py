"""Translate MSIX open requests into the installed host's restricted activation path."""

from pathlib import Path
import sys

from serpens.__main__ import installed_main

if __name__ == "__main__":
    bundle = Path(sys.executable).resolve().parent.parent
    if len(sys.argv) > 1:
        kind = "file" if Path(sys.argv[1]).is_absolute() else "url"
        sys.argv[1:1] = ["--serpens-open", kind]
    raise SystemExit(installed_main(bundle))
