# create-serpens

Create a desktop app using a Python backend and the system WebView. Install uv, Node.js 24 and [platform dependencies](https://github.com/joker20020/serpens/blob/main/docs/release.md) first.

```sh
npm create serpens@latest my-app -- --template vue
cd my-app
npm install
cd src-serpens
# Ubuntu only, before the first sync
# uv venv --python /usr/bin/python3 --system-site-packages
uv sync
cd ..
npm run serpens dev
```

Substitute `react` for `vue` to use React. The `vanilla` template needs no frontend dependency install. For that template run `uv sync` and `uv run --no-sync serpens dev` in `src-serpens/`.

Starters declare Cython and setuptools as development dependencies. For Vue and React run `npm run serpens doctor` to check compiler discovery and `npm run serpens -- build --format bundle` to package the app.

[Build a text counter from a starter](https://github.com/joker20020/serpens/blob/main/docs/quickstart.md)
