# Serpens Desktop

Build desktop apps with Python and a system WebView. Choose a Vue, React or plain HTML frontend. The Python host enforces per-window permissions on IPC requests. Windows 11 x64 and Ubuntu 24.04 x86_64 are the primary targets. macOS support is experimental.

## Create a plain HTML app

Install uv and Python 3.11 or newer. On Ubuntu install the [system dependencies](https://github.com/joker20020/serpens/blob/main/docs/release.md) and use the system Python 3.12 with GI bindings.

```sh
uv tool run --from serpens-desktop serpens init my-app --template vanilla
cd my-app/src-serpens
# Ubuntu only, before the first sync
# uv venv --python /usr/bin/python3 --system-site-packages
uv sync
uv run --no-sync serpens dev
```

Close the window and run `uv run --no-sync serpens doctor` to check compiler discovery. Use `uv run --no-sync serpens build --format bundle` for a directory build. The app bundles CPython and project dependencies. Cython compiles application modules by default. On Windows use Visual Studio C++ Build Tools with the Windows SDK. On Ubuntu install `build-essential` and `python3-dev`.

Set `--compiler` or `SERPENS_CC` to select a toolchain. Use `--python-mode source` to ship Python source files. Native extensions still expose embedded constants. Keep secrets out of the application.

[Vue and React quickstart](https://github.com/joker20020/serpens/blob/main/docs/quickstart.md) · [Build guide](https://github.com/joker20020/serpens/blob/main/docs/release.md) · [Source and issues](https://github.com/joker20020/serpens)
