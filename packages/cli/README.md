# @serpens-app/cli

Run and package a Serpens desktop app from an npm project. The Vue and React starters already include the CLI. To add Serpens to an existing Vite app, install uv and run the following commands from the frontend root.

```sh
npm install -D @serpens-app/cli
npm install @serpens-app/api
npx serpens init
cd src-serpens
# Ubuntu only, before the first sync
# uv venv --python /usr/bin/python3 --system-site-packages
uv sync
cd ..
npx serpens dev
```

The CLI runs the frontend build script and stages the selected IPC mode. The default is Brownfield. Use `npx serpens dev --mode isolation` to try Isolation.

## Build

```sh
npx serpens doctor
npx serpens build --format bundle
```

Native builds use Cython. On Windows install MSVC x64 and the Windows SDK. On Ubuntu install `build-essential` and `python3-dev`. Select a Visual Studio installation or a Unix compiler with `--compiler` or `SERPENS_CC`. To keep application sources use `npx serpens build --format bundle --python-mode source`.

[Build prerequisites and installers](https://github.com/joker20020/serpens/blob/main/docs/release.md) · [CLI and project structure](https://github.com/joker20020/serpens/blob/main/docs/development.md)
