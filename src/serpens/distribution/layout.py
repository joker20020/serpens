"""Names accepted for NSIS upgrades, including installations before versioned directories."""

from pathlib import Path
import re


def installation_root(bundle: Path) -> Path:
    if re.fullmatch(r"payload-[0-9a-f]{16}", bundle.name):
        return bundle.parent
    if bundle.parent.name == "versions" and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+-[0-9a-f]{16}", bundle.name):
        return bundle.parent.parent
    raise ValueError("Invalid installation receipt")


def same_installation(previous, active):
    if not previous.is_absolute() or previous == active:
        return False
    try:
        return installation_root(previous) == installation_root(active)
    except ValueError:
        return False
