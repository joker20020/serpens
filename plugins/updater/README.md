# Serpens Updater

Check, download and install signed application updates from GitHub Releases or a self-hosted HTTPS endpoint. Version 0.1.2 supports both legacy Windows installations and the versioned directory layout in Serpens 0.5.

In a new Serpens project, run the following commands in `src-serpens/`.

```sh
uv sync
uv run --no-sync serpens plugin add serpens-updater
```

For an existing installation run `uv add "serpens-updater>=0.1.2"` in that directory, then rebuild the application. To use the TypeScript client, run `npm install @serpens-app/plugin-updater` at the frontend root.

Configure the verification public key, release endpoints and channel permissions before checking for updates. Keep signing keys on the release machine.

[Configuration, signing and upgrade guide](https://github.com/joker20020/serpens/blob/main/docs/updater.md)
