"""Create a uv-managed desktop starter from the Serpens checkout."""

from argparse import ArgumentParser
from pathlib import Path
import re
import shutil


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    destination = args.directory.resolve()
    name = destination.name
    if not re.fullmatch(r"[a-z][a-z0-9-]+", name):
        parser.error("Choose a project directory name with lowercase letters, digits, and hyphens.")
    if destination.exists():
        parser.error(f"The project directory already exists: {destination}")

    checkout = Path(__file__).resolve().parents[1]
    example = checkout / "examples" / "notes"
    shutil.copytree(checkout / "templates" / "desktop", destination)
    for directory in ("brownfield", "isolation", "sdk", "frame"):
        shutil.copytree(example / directory, destination / directory)
    for filename in ("capabilities.toml", "notes.json"):
        shutil.copy2(example / filename, destination / filename)
    (destination / "pyproject.toml").write_text(
        f'[project]\nname = "{name}"\nversion = "0.1.0"\nrequires-python = ">=3.11"\ndependencies = []\n',
        encoding="utf-8",
    )
    (destination / "serpens.toml").write_text(
        f'[app]\nid = "{name}"\nversion = "0.1.0"\nentry = "app:create_app"\nwindows = ["main"]\n',
        encoding="utf-8",
    )
    print(destination)


if __name__ == "__main__":
    main()
