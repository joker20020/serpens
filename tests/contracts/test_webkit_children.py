from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from serpens.desktop import attach
from serpens.host.webkit_children import close_children


def test_gtk_overlay_lifetime_and_scope():
    app = SimpleNamespace(Gtk=SimpleNamespace(Align=SimpleNamespace(FILL=1, START=2)),
                          config=SimpleNamespace(deferred_windows=("child",), window_geometry=lambda _: (600, 400, True)))
    child = SimpleNamespace(app=app, platform="linux", widget=Mock(), view=Mock(), label="child",
                            root_box=Mock(), close=Mock())
    main = SimpleNamespace(app=app, label="main", is_menu=False, view=Mock(), stack=Mock())
    extra = SimpleNamespace(app=app, label="extra", is_menu=False, view=Mock(), stack=Mock())
    app.windows = {w.label: w for w in (main, child, extra)}
    main.view.get_scale_factor.return_value = 2
    child.view.get_width.return_value = 100
    child.view.get_height.return_value = 50
    attach(child, main, True)
    main.stack.add_overlay.assert_called_once_with(child.root_box)
    pane = child.child_view
    assert pane.control("inner-size", None) == {"width": 200, "height": 100}
    pane.control("set-position", {"x": 16, "y": 32})
    child.root_box.set_margin_top.assert_called_with(16)
    with pytest.raises(ValueError):
        pane.control("set-position", {"x": -5, "y": 6})
    with pytest.raises(ValueError):
        attach(child, child, True)
    assert pane.parent is main
    attach(child, extra, True)
    main.stack.remove_overlay.assert_called_once_with(child.root_box)
    close_children(main)
    child.close.assert_not_called()
    close_children(extra)
    child.close.assert_called_once()
    pane.detach()
    pane.detach()
    extra.stack.remove_overlay.assert_called_once_with(child.root_box)
