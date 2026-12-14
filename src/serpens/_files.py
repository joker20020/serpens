"""Publish finished directories without leaving partially generated output."""

from pathlib import Path
from time import sleep


def publish_directory(staged: Path, destination: Path) -> None:
    # Windows scanners can briefly hold freshly written files open without DELETE sharing.
    delays = (0, 0.05, 0.1, 0.2, 0.4, 0.8, 1.6, 2.0, 2.0, 2.0)
    for attempt, delay in enumerate(delays, start=1):
        if delay:
            sleep(delay)
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(f"Output directory already exists: {destination}")
        try:
            staged.rename(destination)
            return
        except OSError as error:
            if getattr(error, "winerror", None) not in (5, 32, 33) or attempt == len(delays):
                raise
