"""Run the example with the repository's uv environment and current WebView SDK."""
from argparse import ArgumentParser
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from serpens.scaffold import create_project


def prepare(root: Path) -> None:
    source = Path(__file__).resolve().parent
    # Borrow the vanilla starter's SDK and CSP for both IPC modes. Keep the
    # runnable directory under this checkout so the CLI finds its .venv.
    starter = create_project(root / "starter", template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    for name in ("app.py", "serpens.toml", "capabilities.toml"):
        shutil.copyfile(source / name, root / name)
    for name in ("sdk", "frame", "icons"):
        shutil.copytree(starter / name, root / name)
    for name in ("wave.css", "wave.js"):
        shutil.copyfile(source / name, root / "sdk" / name)
    view = (source / "view.html").read_text(encoding="utf-8")
    for mode in ("brownfield", "isolation"):
        html = (starter / mode / "index.html").read_text(encoding="utf-8")
        start = html.index('<main id="app">')
        end = html.index("</main>", start) + len("</main>")
        html = html[:start] + view + html[end:]
        html = html.replace("/startup.css", "/wave.css").replace("/desktop.js", "/wave.js")
        (root / mode).mkdir()
        (root / mode / "index.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--mode", choices=("brownfield", "isolation"), default="brownfield")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    # WebView2 may still hold its profile lock for a moment after the host exits.
    cache = Path(__file__).resolve().parent / ".serpens"
    cache.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=cache) as temp:
        prepare(Path(temp))
        command = [sys.executable, "-m", "serpens", "dev", "--project", temp,
                   "--dev-profile", str(cache / "desktop"), "--mode", args.mode]
        sys.exit(subprocess.call(command + (["--verify"] if args.verify else [])))
