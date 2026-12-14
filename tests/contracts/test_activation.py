import os
import subprocess
import sys
import time

import pytest

from serpens.activation import Inbox, parse_open
from serpens.config import ProjectConfig


@pytest.fixture
def project(tmp_path):
    (tmp_path / "serpens.toml").write_text("""
[app]
id = "demo"
windows = ["main"]
[app.activation]
single_instance = true
capacity = 2
ttl_seconds = 5
[[build.file_associations]]
id = "note"
extensions = ["memo", "note"]
name = "Test Note"
mime = "application/x-test"
[[build.protocols]]
id = "open-note"
schemes = ["sp-notes"]
hosts = ["open"]
paths = ["/view"]
""")
    return ProjectConfig.load(tmp_path)


@pytest.mark.parametrize("fragment", [
    'extensions=["exe"]', 'extensions=[".memo"]', 'extensions=["a","a"]',
    'mime="invalid"', 'name=""', 'icon="../outside.ico"', 'id="foo/bar"',
    'schemes=["https"]', 'schemes=["file"]', 'schemes=["sp-notes","sp-notes"]',
    'hosts=["*"]', 'paths=["../edit"]', 'paths=["/foo?arg"]',
])
def test_bad_declaration(project, fragment):
    field = fragment.split("=")[0]
    path = project.root / "serpens.toml"
    lines = path.read_text().splitlines()
    if field == "icon":
        lines.insert(lines.index("[[build.protocols]]"), fragment)
    path.write_text("\n".join(fragment if line.startswith(field+" =") else line for line in lines))
    with pytest.raises(ValueError):
        ProjectConfig.load(project.root)


@pytest.mark.parametrize("url", [
    "--doctor", "--report=x", "https://open/view", "sp-notes://unknown/view",
    "sp-notes://open/edit", "sp-notes://user@open/view", "sp-notes://open:9/view",
    "sp-notes://open/view?x=%FF", "sp-notes://open/view?x=%0d",
    "sp-notes://open/view?x=%0", "sp-notes://open/view?x=" + "a"*4100,
    "sp-notes://open/%2e%2e/view", "sp-notes://open/view?bad=1 2",
])
def test_reject_external_data(project, url):
    with pytest.raises(ValueError):
        parse_open(project, ["url", url])


def test_open_arguments(project):
    url = "sp-notes://open/view?q=%E4%B8%AD%20A&name=--doctor"
    assert parse_open(project, ["url", url]) == [("url", "open-note", url)]
    files = [project.root / name for name in ["中文 A.v2.MEMO", "B.note"]]
    for file in files:
        file.touch()
    assert parse_open(project, ["file", *map(str, files)]) == [("file", "note", str(f)) for f in files]
    files[0].unlink()
    for args in [["file", str(files[0])], ["file", "--verify"], ["file", str(project.root / "serpens.toml")],
                 ["url", url, "--report"], ["file"], []]:
        with pytest.raises(ValueError):
            parse_open(project, args)


def test_queue_limits_expiry_and_idempotence(project):
    event = ("url", "open-note", "sp-notes://open/view")
    with Inbox(project.activation) as inbox:
        assert inbox.enqueue([event], ids=["x"], now=1)
        assert inbox.enqueue([event], ids=["x"], now=2)
        assert not inbox.enqueue([event, event], now=2)
        assert inbox.enqueue([event], ids=["y"], now=2)
        assert [item["requestId"] for item in inbox.pending(now=2)] == ["x", "y"]
        inbox.ack("x")
        assert inbox.enqueue([event], ids=["x"], now=3)
        assert [item["requestId"] for item in inbox.pending(now=3)] == ["y"]
        assert not inbox.pending(now=8)


@pytest.mark.skipif(os.name != "nt", reason="Windows session lock")
def test_simultaneous_cold_launches_elect_one_owner(tmp_path):
    code = """
from pathlib import Path
import sys
import time
from serpens.activation import ActivationOptions, Inbox

root = Path(sys.argv[1])
index = sys.argv[2]
with Inbox(ActivationOptions(capacity=4), root, "test") as inbox:
    assert inbox.enqueue([("focus", "", "")])
    (root / (index + ".ready")).write_text(str(inbox.primary))
    until = time.monotonic() + 20
    while not (root / "release").exists() and time.monotonic() < until:
        time.sleep(0.02)
"""
    from serpens.activation import ActivationOptions
    processes = []
    try:
        for index in range(4):
            processes.append(subprocess.Popen([sys.executable, "-c", code, str(tmp_path), str(index)]))
        deadline = time.monotonic() + 15
        while len(list(tmp_path.glob("*.ready"))) < 4 and time.monotonic() < deadline:
            assert all(p.poll() is None for p in processes)
            time.sleep(0.05)
        with Inbox(ActivationOptions(capacity=4), tmp_path, "test") as other:
            assert not other.primary and len(other.pending()) == 4
            assert not other.enqueue([("focus", "", "")])
        assert sum(p.read_text() == "True" for p in tmp_path.glob("*.ready")) == 1
    finally:
        (tmp_path / "release").touch()
        results = [p.wait(timeout=10) for p in processes]
    assert results == [0] * 4
    with Inbox(ActivationOptions(), tmp_path, "test") as fresh:
        assert fresh.primary and not fresh.pending()
