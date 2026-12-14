"""Exercise independent plugin descriptors, policy boundaries, disk and loopback behavior."""

from concurrent.futures import Future, CancelledError
import json
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
import time
import tomllib
from urllib.request import urlopen
from urllib.error import HTTPError

import pytest

from serpens import AppPaths, CommandContext
from serpens.extensions.base import Refused
from serpens.extensions.catalog import CATALOG
from serpens.extensions.launch import parse_arguments
from serpens.extensions.network import endpoint
from serpens.extensions.storage import FileSystem, PersistedScope, SQL, Store, Vault
from serpens.extensions.system import OS, Log, Shell
from serpens.extensions.interaction import Positioner, WindowState


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setattr(AppPaths, "app_data_dir", lambda _: tmp_path / "data")
    return SimpleNamespace(root=tmp_path, package_id="example", activation=SimpleNamespace(single_instance=True),
                           plugins=tuple((name, "serpens-" + name) for name in CATALOG),
                           plugin_options={name: {} for name in CATALOG})


def test_desktop_descriptors(config):
    build = runpy.run_path(str(Path(__file__).parents[2] / "plugins/desktop/build.py"))
    assert len(CATALOG) == 23
    for name, spec in CATALOG.items():
        descriptor = tomllib.loads(build["manifest"](name))
        service = spec.load()(name, config)
        try:
            for command in spec.commands.split():
                assert callable(getattr(service, command))
                assert descriptor["permissions"][name + ":" + command]["commands"] == [name + "." + command]
            if spec.event:
                assert descriptor["permissions"][name + ":listen"]["events"] == [name + "." + spec.event]
        finally:
            service.close()
        assert service.closed


def test_cli_arguments(config):
    config.plugin_options["cli"]["arguments"] = ["note"]
    args = ["--note=中文 name"]
    assert json.loads(parse_arguments(config, args)[2]) == args
    for invalid in ([], args * 2, ["--verify"], ["-x=5"], ["--note=foo\n"], ["--note=" + "a"*257]):
        with pytest.raises(ValueError):
            parse_arguments(config, invalid)
    config.plugins = ()
    with pytest.raises(ValueError):
        parse_arguments(config, args)


def test_persistent_approval_and_files(config):
    config.plugin_options["persistedscope"]["resources"] = {"notes": {}}
    config.plugin_options["fs"]["require_approval"] = ["notes"]
    permissions = PersistedScope("persistedscope", config)
    files = FileSystem("fs", config)
    assert files.call("write", "notes", path="one", data="A")["code"] == "APPROVAL_REQUIRED"
    assert permissions.grant("notes")
    assert files.call("write", "notes", path="a/你好.txt", data="雪")["ok"]
    assert files.call("read", "notes", path="a/你好.txt")["value"] == {"data": "雪"}
    for path in ["../abc", "", "nul", "/etc/test", "sub\\file", "a:b", "a/./b", "C:/Windows"]:
        assert files.call("write", "notes", path=path, data="X")["code"] == "INVALID_PATH"
    assert files.call("write", "notes", path="one", data="x"*50000)["code"] == "TOO_LARGE"
    assert permissions.call("revoke", "notes")["ok"]
    assert files.call("list", "notes")["code"] == "APPROVAL_REQUIRED"


class Document:
    label = "main"

    def __init__(self):
        self.events = []
        self.cleanup = []
        self.origin = {"x": -1200, "y": 100}
        self.size = {"width": 640, "height": 480}
        self.position = {"x": -1100, "y": 200}
        self.maximized = False

    def is_maximized(self):
        return self.future(self.maximized)

    def maximize(self):
        self.maximized = True
        return self.future()

    def unmaximize(self):
        self.maximized = False
        return self.future()

    @staticmethod
    def future(value=None):
        f = Future()
        f.set_result(value)
        return f

    def on_close(self, callback):
        self.cleanup.append(callback)
        return self.future()

    def emit(self, name, event):
        self.events.append((name, event))
        return self.future()

    def current_monitor(self):
        return self.future({"workArea": {"position": self.origin, "size": {"width": 1200, "height": 900}}})

    def outer_size(self):
        return self.future(self.size)

    def outer_position(self):
        return self.future(self.position)

    def set_position(self, x, y):
        self.position = dict(x=x, y=y)
        return self.future()

    def set_outer_size(self, width, height):
        self.size = dict(width=width, height=height)
        return self.future()


def test_window_relative_position_and_restore(config):
    doc = Document()
    ctx = CommandContext(window=doc)
    position = Positioner("positioner", config)
    state = WindowState("windowstate", config)
    assert state.call("save", "main", context=ctx)["ok"]
    assert state.call("save", "other", context=ctx)["code"] == "WRONG_WINDOW"
    assert position.call("position", "main", context=ctx, horizontal="right", vertical="bottom")["value"] == {
        "x": -640, "y": 520}
    relative = {"x": -1150, "y": 100, "width": 750, "height": 600}
    assert position.call("position", "main", context=ctx, horizontal="center", vertical="center",
                         relative=relative)["value"] == {"x": -1095, "y": 160}
    doc.maximized = True
    assert state.call("save", "main", context=ctx)["ok"]
    doc.origin = {"x": 200, "y": 100}
    assert state.call("restore", "main", context=ctx)["ok"]
    assert doc.position == {"x": 300, "y": 200}
    assert doc.maximized


def test_watch_and_document_cleanup(config):
    doc = Document()
    ctx = CommandContext(window=doc)
    service = FileSystem("fs", config)
    try:
        for _ in range(3):
            assert service.call("watch", "docs", path="notes", context=ctx)["ok"]
            assert service.call("unwatch", "docs", path="notes", context=ctx)["ok"]
        assert service.call("watch", "docs", path="notes", context=ctx)["ok"]
        assert len(doc.cleanup) == 1
        assert service.call("write", "docs", path="notes", data="abc")["ok"]
        end = time.monotonic() + 3
        while time.monotonic() < end and not doc.events:
            time.sleep(.02)
        assert doc.events == [("fs.changed", {"scope": "docs", "value": {"path": "notes", "exists": True}})]
        doc.cleanup[0]()
        assert not service.watchers
    finally:
        service.close()


def test_store_and_vault(config):
    doc = Document()
    service = Store("store", config)
    assert service.call("set", "prefs", key="x", value=[42], context=CommandContext(app=doc))["ok"]
    assert doc.events == [("store.changed", {"scope": "prefs", "value": {"key": "x", "operation": "set"}})]
    assert Store("store", config).call("get", "prefs", key="x")["value"]["data"] == [42]
    vault = Vault("stronghold", config)
    vault.unlock("private", b"test-vault-password")
    assert vault.call("set", "private", key="x", value="private record")["ok"]
    assert b"private record" not in (vault.directory("private") / "vault.bin").read_bytes()
    assert vault.call("lock", "private")["ok"]
    assert vault.call("get", "private", key="x")["code"] == "LOCKED"
    with pytest.raises(Refused):
        vault.unlock("private", b"wrong")
    vault.unlock("private", b"test-vault-password")
    assert vault.call("get", "private", key="x")["value"]["data"] == "private record"
    vault.close()
    assert not vault._keys


def test_sql_atomic_migrations_and_named_statements(config):
    sql = SQL("sql", config)
    migrations = ["CREATE TABLE notes (body TEXT)", "INVALID"]
    sql.options.update(migrations={"notes": migrations}, resources={
        "insert": {"database": "notes", "statement": "INSERT INTO notes VALUES (?)"},
        "list": {"database": "notes", "statement": "SELECT body FROM notes"},
    })
    assert sql.call("execute", "list", params=[])["code"] == "IO_ERROR"
    migrations.pop()
    assert sql.call("execute", "insert", params=["Test"])["ok"]
    assert sql.call("execute", "list", params=[])["value"]["rows"] == [("Test",)]
    migrations[0] += " "
    assert sql.call("execute", "list", params=[])["code"] == "MIGRATION_MISMATCH"
    assert sql.call("execute", "unknown", params=[])["code"] == "UNDECLARED_RESOURCE"


def test_loopback_and_transfer(config):
    ctx = CommandContext(window=Document())
    (config.root / "hello").write_text("Hello", encoding="utf-8")
    config.plugin_options["localhost"]["resources"] = {"local": {"files": {"/hello": "hello"}}}
    local = CATALOG["localhost"].load()("localhost", config)
    try:
        origin = local.call("start", "local", context=ctx)["value"]["origin"]
        with pytest.raises(HTTPError) as error:
            urlopen(origin + "/not-listed", timeout=2)
        assert error.value.code == 404
        for name in ("http", "upload"):
            config.plugin_options[name]["resources"] = {"read": {"url": origin + "/hello"}}
        http = CATALOG["http"].load()("http", config)
        transfer = CATALOG["upload"].load()("upload", config)
        assert http.call("get", "read")["value"]["text"] == "Hello"
        assert http.call("get", "other")["code"] == "UNDECLARED_RESOURCE"
        assert transfer.call("download", "read", context=ctx)["value"]["bytes"] == 5
        assert (transfer.directory("read") / "incoming.bin").read_bytes() == b"Hello"
        assert ctx.window.events[-1][1]["value"] == {"done": 5, "total": 5}
        ctx.window.cleanup[0]()
        assert not local.live
    finally:
        local.close()
    for target in ["file:///tmp/file", "http://example.com", "https://u@example.com", "https://example.com/#x"]:
        with pytest.raises(Refused):
            endpoint(target)


def test_os_rotation_and_fixed_shell(config):
    assert OS("os", config).call("info", "system")["value"]["data"]
    log = Log("log", config)
    for _ in range(70):
        assert log.call("write", "main", message="a"*4000, level="INFO")["ok"]
    assert (log.directory("main") / "app.log.1").exists()
    shell = Shell("shell", config)
    shell.options["resources"] = {"version": {"program": sys.executable, "args": ["--version"]}}
    assert shell.call("run", "other")["code"] == "UNDECLARED_RESOURCE"
    assert shell.call("run", "version", args=["--help"])["code"] == "INVALID_ARGUMENT"
    assert shell.call("run", "version")["value"]["exitCode"] == 0
    ctx = CommandContext()
    ctx._cancelled.set()
    with pytest.raises(CancelledError):
        shell.call("run", "version", context=ctx)
    shell.close()
    assert not shell.children
