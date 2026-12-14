"""Exercise GTK and AppKit drag callbacks with native file lists and pasteboards."""

from functools import lru_cache
import os
import sys

import pytest

from serpens.__main__ import _host, load_app
from serpens.config import ProjectConfig
from serpens.plugins import prepare_plugins
from serpens.scaffold import create_project


def gtk_drag(main, path):
    state = main.file_drop
    files = main.app.Gdk.FileList.new_from_array([main.app.Gio.File.new_for_path(str(path))])
    assert state.target.get_widget() == main.view
    assert state.target.get_preload()
    for leave in (True, False):
        assert state.on_enter(state.target, 1, 2) == state.copy
        state.loaded(state.files(files))
        if leave:
            assert state.on_motion(state.target, 4, 6) == state.copy
            state.target.emit("leave")
        else:
            assert state.on_drop(state.target, files, 8, 9)
    return main.view.get_scale_factor()


@lru_cache(maxsize=1)
def cocoa_info_class():
    import AppKit as NS
    import Foundation as F
    import objc

    # This fixture supplies only the selectors read by Serpens. Declaring the
    # full NSDraggingInfo protocol would also require unrelated source methods.
    class SerpensTestDragInfo(F.NSObject):
        @objc.typedSelector(b"Q@:")
        def draggingSourceOperationMask(self):
            return NS.NSDragOperationCopy

        @objc.typedSelector(F.NSPoint.__typestr__ + b"@:")
        def draggingLocation(self):
            return self.location

        @objc.typedSelector(b"@@:")
        def draggingPasteboard(self):
            return self.board

    return SerpensTestDragInfo


def cocoa_drag(main, path):
    import AppKit as NS
    import Foundation as F

    info = cocoa_info_class().alloc().init()
    info.location = main.view.convertPoint_toView_((8, 9), None)
    info.board = NS.NSPasteboard.pasteboardWithUniqueName()
    try:
        assert info.board.writeObjects_([F.NSURL.fileURLWithPath_(str(path))])
        assert main.view.draggingEntered_(info) == NS.NSDragOperationCopy
        assert main.view.draggingUpdated_(info) == NS.NSDragOperationCopy
        main.view.draggingExited_(info)
        assert main.view.draggingEntered_(info) == NS.NSDragOperationCopy
        assert main.view.prepareForDragOperation_(info)
        assert main.view.performDragOperation_(info)
        main.view.concludeDragOperation_(info)
        return main.widget.backingScaleFactor()
    finally:
        info.board.releaseGlobally()


@pytest.mark.skipif(sys.platform not in {"darwin", "linux"} or os.getenv("SERPENS_TEST_UNIX_DESKTOP") != "1",
                    reason="Requires the native Unix desktop acceptance environment")
@pytest.mark.parametrize("mode", [os.environ["IPC_MODE"]] if os.getenv("IPC_MODE") else ["brownfield", "isolation"])
def test_webkit_native_drag_callbacks(mode, tmp_path):
    project = create_project(tmp_path / "file-drop", template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    with (project / "capabilities.toml").open("a", encoding="utf-8") as capabilities:
        capabilities.write("""
[[capabilities.grants]]
permission = "serpens:system-listen"
allow = ["tauri://drag-enter", "tauri://drag-over", "tauri://drag-leave", "tauri://drag-drop"]
""")
    config = ProjectConfig.load(project, mode=mode)
    app = load_app(config)
    mac = sys.platform == "darwin"
    plan = prepare_plugins(config, app, platform="macos" if mac else "linux")
    with plan.activate(app) as plugins, _host(config, app, tmp_path / "profile", None, plugins, visible=True) as host:
        main = host.windows["main"]
        assert main.run("""await (async () => {
            const events = [];
            let done;
            window.dropEvents = new Promise(resolve => {done = resolve});
            for (const kind of ["enter", "over", "leave", "drop"]) {
              await window.serpens.listen("serpens.system", {event: "tauri://drag-" + kind}, e => {
                events.push(e);
                if (kind === "drop") done(events);
              });
            }
            return true;
        })()""")
        file = tmp_path / "文件 1.txt"
        file.write_text("local file")
        scale = (cocoa_drag if mac else gtk_drag)(main, file)
        events = main.run("await window.dropEvents")
        assert [event["event"] for event in events] == [
            "tauri://drag-" + kind for kind in ("enter", "over", "leave", "enter", "drop")]
        assert all(event["source"] == "main" for event in events)
        assert events[0]["payload"]["paths"] == [str(file)]
        assert "paths" not in events[1]["payload"]
        assert events[2]["payload"] == {}
        assert events[4]["payload"]["paths"] == [str(file)]
        assert events[4]["payload"]["position"]["x"] == round(8 * scale)
        assert not main.file_drop.active
