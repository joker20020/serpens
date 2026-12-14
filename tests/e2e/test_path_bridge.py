from serpens.__main__ import load_app
from serpens.config import ProjectConfig
from serpens.plugins import prepare_plugins
from serpens.scaffold import create_project


def test_desktop_paths_are_scoped_by_directory_and_window(native, tmp_path, monkeypatch):
    project = tmp_path / "path-acceptance"
    desktop = create_project(project, template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    manifest = desktop / "serpens.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(
        'windows = ["main"]', 'windows = ["main", "settings"]'), encoding="utf-8")
    with (desktop / "capabilities.toml").open("a", encoding="utf-8") as capabilities:
        capabilities.write('''

[[capabilities.grants]]
permission = "serpens:path-resolve"
allow = ["app-data", "app-config", "app-cache", "desktop", "documents", "downloads", "music", "videos"]

[[capabilities]]
windows = ["settings"]
platforms = ["windows", "linux"]
origin = "app"

[[capabilities.grants]]
permission = "serpens:path-resolve"
allow = ["documents", "videos"]
deny = ["videos"]
''')

    config = ProjectConfig.load(desktop, mode=native.mode)
    app = load_app(config)
    plan = prepare_plugins(config, app, platform=native.platform)
    directories = {
        "appDataDir": "app-data", "appConfigDir": "app-config", "appCacheDir": "app-cache",
        "desktopDir": "desktop", "documentDir": "documents", "downloadDir": "downloads",
        "audioDir": "music", "videoDir": "videos",
    }
    expected = {}
    for method, directory in directories.items():
        try:
            path = app.paths.resolve(directory)
        except FileNotFoundError:
            expected[method] = None
        else:
            assert path.is_absolute()
            expected[method] = str(path)
    with plan.activate(app) as plugins:
        host = native.make_host(desktop, tmp_path / "profile", native.mode,
                                commands=app.commands, topics=app.topics, plugins=plugins)
        with native.running(host):
            main, settings = host.windows["main"], host.windows["settings"]
            assert {method: main.run(f"await window.serpens.path.{method}()") for method in directories} == expected
            assert settings.run("await window.serpens.path.documentDir()") == expected["documentDir"]

            def unavailable(*_):
                raise FileNotFoundError("Directory disabled")

            monkeypatch.setattr(type(app.paths), "resolve", unavailable)
            assert main.run("await window.serpens.path.audioDir() === null") is True
            for method in ("appDataDir", "videoDir"):
                denial = f"await window.serpens.path.{method}().catch(error => error.message)"
                assert settings.run(denial) == "PERMISSION_DENIED"
            assert main.run('await window.serpens.invoke("serpens.path.resolve", {directory: "../downloads"})'
                            '.catch(error => error.message)') == "PERMISSION_DENIED"
            assert main.run('await window.serpens.invoke("serpens.path.resolve", '
                            '{directory: "app-data", appId: "other-app"})'
                            '.catch(error => error.message)') == "INVALID_ARGUMENT"
