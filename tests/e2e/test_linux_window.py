from base64 import b64decode
import shutil
import subprocess

import pytest

from test_bridge import EXAMPLE, make_app


def test_linux_window_uses_configured_title_and_icon(native, tmp_path):
    if native.platform != "linux":
        pytest.skip("Requires a GTK desktop.")
    if native.desktop == "wayland":
        # Geometry queries on a previous, iconless window must not affect the
        # Wayland application ID of subsequent windows in this process.
        with native.running(make_app(native, EXAMPLE, tmp_path / "warmup", native.mode, visible=True)) as first:
            surface = first.windows["main"].widget.get_surface()
            assert isinstance(surface, first.wayland_toplevel)
    project = tmp_path / "project"
    shutil.copytree(EXAMPLE, project)
    config = project / "serpens.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace("[app]\n", '[app]\ntitle = "档案索引"\n', 1)
        + '\n[app.icon]\nlinux = "图标.png"\n',
        encoding="utf-8",
    )
    (project / "图标.png").write_bytes(b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAIAAAABCAYAAAD0In+KAAAADklEQVR4nGP4z8AAQv8BD/kD/YURmXYAAAAASUVORK5CYII="
    ))
    application = make_app(native, project, tmp_path / "profile", native.mode, visible=True)
    with native.running(application) as host:
        main = host.windows["main"].widget
        assert main.get_title() == "档案索引"
        assert host.windows["settings"].widget.get_title() == "档案索引"
        if native.desktop == "x11":
            assert (host.window_icon.get_width(), host.window_icon.get_height()) == (2, 1)
            if xprop := shutil.which("xprop"):
                import gi

                gi.require_version("GdkX11", "4.0")
                from gi.repository import GdkX11

                surface = main.get_surface()
                main.get_display().sync()
                props = subprocess.run(
                    [xprop, "-id", str(GdkX11.X11Surface.get_xid(surface)), "_NET_WM_ICON"],
                    capture_output=True, check=True, text=True, timeout=10,
                )
                assert "(2 x 1)" in props.stdout
