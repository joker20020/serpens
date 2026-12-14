"""Permission, lifecycle and payload tests without initialising GTK or AppKit."""

from types import SimpleNamespace

import pytest

from serpens.host.webkit_drop import FileDrop, GtkDrop, attach_gtk, create_cocoa_view, paths, permissions


def make_window(*allowed):
    events = []

    def receive(kind, payload):
        events.append((kind, payload))
        return 1

    def allows(peer, name, resource):
        return (peer.window == "main" and peer.origin == "app" and peer.platform == "linux"
                and name == "serpens:system-listen" and resource in {"tauri://drag-" + key for key in allowed})

    authority = SimpleNamespace(allows=allows)
    window = SimpleNamespace(platform="linux", app=SimpleNamespace(authority=authority), ready=True,
                             label="main", session=SimpleNamespace(system_event=receive))
    return window, events


def test_no_drag_grant_does_not_install_native_controllers():
    window, _ = make_window()
    attach_gtk(window)
    assert not hasattr(window, "file_drop")
    window.platform = "macos"
    base = SimpleNamespace(alloc=lambda: SimpleNamespace(initWithFrame_configuration_=lambda *_: "plain"))
    assert create_cocoa_view(window, base, None, None) == "plain"
    assert not hasattr(window, "file_drop")


def test_only_local_paths_and_copy_on_authorized_drop():
    assert paths([None, "https://example.org", "./foo", "file:///tmp/a", "/bad\0name",
                  "/\udc80", "/tmp/目录"]) == ["/tmp/目录"]
    assert len(paths(["/path"] * 33)) == 32
    assert paths(["/a", "/" + "x" * 4000]) == ["/a"]
    window, events = make_window("enter", "over", "leave")
    drag = FileDrop(window, permissions(window))
    assert drag.begin(4, 2, 1.5)
    drag.loaded(["/tmp/文件"])
    drag.move(8, 6, 2)
    drag.leave()
    assert events == [
        ("drag-enter", {"position": {"x": 6, "y": 3}, "paths": ["/tmp/文件"]}),
        ("drag-over", {"position": {"x": 16, "y": 12}}),
        ("drag-leave", {}),
    ]
    assert drag.begin(1, 1, 1)
    assert not drag.drop(["/private"], 3, 5, 2)
    assert not drag.active
    assert all(kind != "drag-drop" for kind, _ in events)


@pytest.mark.parametrize("stale", [True, False])
def test_gtk_async_preload_and_session_change(stale):
    window, events = make_window("drop")
    local = SimpleNamespace(is_native=lambda: True, get_path=lambda: "/tmp/文件")
    remote = SimpleNamespace(is_native=lambda: False, get_path=lambda: "/remote")
    files = SimpleNamespace(get_files=lambda: [local, remote])
    assert GtkDrop.files(files) == ["/tmp/文件"]
    drag = FileDrop(window, permissions(window))
    assert drag.begin(1, 2, 1)
    drag.move(3, 4, 1)
    if stale:
        window.session = None
    drag.loaded(GtkDrop.files(files))
    assert drag.drop(GtkDrop.files(files), 5, 6, 2) is not stale
    assert events == ([] if stale else [("drag-drop", {"position": {"x": 10, "y": 12}, "paths": ["/tmp/文件"]})])
