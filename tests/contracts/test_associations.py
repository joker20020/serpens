from types import SimpleNamespace

import pytest

from serpens.activation import FileType, Protocol
from serpens.windows_associations import CLASSES, COMMAND, RECEIPT, _model, reconcile


class MemoryRegistry:
    def __init__(self):
        self.data = {}
        self.fail = None

    def exists(self, path):
        return any(k == path or k.startswith(path + "\\") for k, _ in self.data)

    def get(self, path, name):
        return self.data.get((path, name))

    def set(self, path, name, data):
        if self.fail == (path, name):
            self.fail = None
            raise OSError("simulated registry failure")
        if data is None:
            del self.data[path, name]
        else:
            self.data[path, name] = data

    def clean(self, paths):
        pass


REG = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\demo"
URL = CLASSES + r"\sp-test"
PROG = CLASSES + r"\Serpens.demo.note"
OPEN = URL + "\\" + COMMAND, ""


def setup(bundle, extension="memo", scheme="sp-test"):
    build = SimpleNamespace(file_associations=[FileType("note", (extension,), "Note", icon="icon.ico")],
                            protocols=[Protocol("open", (scheme,), ("open",), ("/",))])
    return _model(SimpleNamespace(package_id="demo", title="Demo", build=build, plugins=()), bundle)


@pytest.mark.parametrize("versioned", [False, True])
def test_upgrade_changes_only_managed_entries(tmp_path, versioned):
    a, b = (tmp_path / ("payload-" + c*16) for c in "ab")
    if versioned:
        b = tmp_path / "versions" / ("1.0.0-" + "b"*16)
    registry = MemoryRegistry()
    choice = (CLASSES + r"\.memo", "")
    registry.data[choice] = ("Existing.Editor", 1)
    registry.data[REG, "BundleDirectory"] = str(a), 1
    reconcile(registry, "demo", a, setup(a))
    assert registry.get(*choice) == ("Existing.Editor", 1)
    assert registry.get(*OPEN)[0].endswith('--serpens-open url "%1"')
    assert registry.get(PROG + "\\" + COMMAND, "")[0].endswith('--serpens-open file "%1"')
    assert registry.get(PROG + r"\DefaultIcon", "")[0].endswith('icon.ico",0')
    assert registry.get(CLASSES + r"\.memo\OpenWithProgids", "Serpens.demo.note") == (None, 0)
    assert not any("UserChoice" in path for path, _ in registry.data)

    registry.data[REG, "BundleDirectory"] = str(b), 1
    original = registry.data.copy()
    registry.fail = (REG, RECEIPT)
    with pytest.raises(OSError):
        reconcile(registry, "demo", b, setup(b, "memo2", "sp-edit"))
    assert registry.data == original
    reconcile(registry, "demo", b, setup(b, "memo2", "sp-edit"))
    assert not registry.exists(URL)
    assert not registry.exists(CLASSES + r"\.memo\OpenWithProgids")
    assert str(b) in registry.get(PROG + "\\" + COMMAND, "")[0]
    assert registry.exists(CLASSES + r"\sp-edit")
    reconcile(registry, "demo", b, None)
    assert registry.data == {choice: ("Existing.Editor", 1), (REG, "BundleDirectory"): (str(b), 1)}


def test_foreign_protocol_never_overwritten_or_removed(tmp_path):
    bundle = tmp_path / ("payload-" + "a"*16)
    registry = MemoryRegistry()
    registry.data[REG, "BundleDirectory"] = str(bundle), 1
    registry.data[OPEN] = "other", 1
    before = registry.data.copy()
    with pytest.raises(ValueError, match="another application"):
        reconcile(registry, "demo", bundle, setup(bundle))
    assert registry.data == before
    del registry.data[OPEN]
    reconcile(registry, "demo", bundle, setup(bundle))
    registry.data[OPEN] = "new owner", 1
    reconcile(registry, "demo", bundle, None)
    assert registry.get(*OPEN) == ("new owner", 1)
    assert not registry.exists(PROG)
