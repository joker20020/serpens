"""Build hooks, validation of collected files and icon generation."""

from pathlib import Path
import os
import subprocess
import sys

from serpens.ipc.desktop import declared_file


def validate_payload(config, destination=None):
    for external, files in ((False, config.build.resources), (True, config.build.external_bins)):
        for name in files:
            source = declared_file(config, name, external)
            if external and os.name != "nt" and not os.access(source, os.X_OK):
                raise ValueError(f"External program is not executable: {name}")
            if destination is not None:
                file = destination / name
                if not file.is_file() or file.stat().st_size != source.stat().st_size:
                    raise ValueError(f"File missing from staged application: {name}")


def hook(config, when, target, output):
    command = getattr(config.build, when)
    if not command:
        return
    executable, *args = command
    if executable == "{python}":
        executable = sys.executable
    env = {**os.environ, "SERPENS_OUTPUT": str(output), "SERPENS_FORMAT": target, "SERPENS_MODE": config.mode}
    try:
        subprocess.run([executable, *args], cwd=config.root, check=True, env=env)
    except subprocess.CalledProcessError as error:
        raise ValueError(f"build.{when} failed with exit code {error.returncode}") from error


def make_icons(source: Path, output: Path):
    from PIL import Image, ImageOps

    with Image.open(source, formats=["PNG", "JPEG", "WEBP", "ICO"]) as opened:
        if max(opened.size) > 4096:
            raise ValueError("Image is too large")
        image = ImageOps.exif_transpose(opened).convert("RGBA")
    square = max(image.size)
    canvas = Image.new("RGBA", (square, square))
    canvas.paste(image, ((square - image.width) // 2, (square - image.height) // 2))
    output.mkdir(parents=True, exist_ok=True)
    icons = {}
    for edge in (16, 24, 32, 44, 48, 64, 128, 150, 256, 512, 1024):
        icon = canvas.resize((edge, edge), Image.Resampling.LANCZOS)
        icon.save(output / f"{edge}x{edge}.png")
        icons[edge] = icon
    icons[256].save(output / "icon.ico", sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
    icons[1024].save(output / "icon.icns")
    return output
