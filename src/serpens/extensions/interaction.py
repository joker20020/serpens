"""Document-owned geometry, modal selection, clipboard and named open targets."""

from base64 import b64decode, b64encode
import ctypes as c
from io import BytesIO
import json
import os
import subprocess
import sys
from urllib.parse import urlsplit

from .base import Service, Refused, atomic, child
from . import native


class Dialog(Service):
    def _show(self, kind, scope, ctx):
        spec = self.setting(scope)
        if sys.platform != "win32":
            return native.dialog(ctx, kind, spec)
        import tkinter as tk
        from tkinter import filedialog, messagebox

        with self._mutex:
            root = tk.Tk()
            root.withdraw()
            try:
                options = {"parent": root, "title": spec["title"]}
                if kind == "confirm":
                    return {"accepted": messagebox.askyesno(message=spec["message"], **options)}
                method = filedialog.askopenfilename if kind == "open" else filedialog.asksaveasfilename
                return {"path": method(**options) or None}
            finally:
                root.destroy()

    def open(self, scope, ctx):
        return self._show("open", scope, ctx)

    def save(self, scope, ctx):
        return self._show("save", scope, ctx)

    def confirm(self, scope, ctx):
        return self._show("confirm", scope, ctx)


class Clipboard(Service):
    def _exchange(self, fmt, data=None):
        from ctypes import wintypes as w

        ui, kernel = c.WinDLL("user32"), c.WinDLL("kernel32")
        ui.CreateWindowExW.restype = w.HWND
        ui.GetClipboardData.restype = ui.SetClipboardData.restype = w.HANDLE
        kernel.GlobalAlloc.restype = w.HANDLE
        kernel.GlobalLock.restype = c.c_void_p
        kernel.GlobalSize.restype = c.c_size_t
        with self._mutex:
            window = ui.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)
            if not window:
                raise Refused("UNAVAILABLE")
            try:
                if not ui.OpenClipboard(w.HWND(window)):
                    raise Refused("BUSY")
                try:
                    if data is None:
                        handle = w.HANDLE(ui.GetClipboardData(fmt))
                        if not handle:
                            raise Refused("EMPTY")
                        size = kernel.GlobalSize(handle)
                        if not 0 < size <= 8 * 1024**2:
                            raise Refused("TOO_LARGE")
                        pointer = kernel.GlobalLock(handle)
                        if not pointer:
                            raise Refused("BUSY")
                        try:
                            return c.string_at(pointer, size)
                        finally:
                            kernel.GlobalUnlock(handle)
                    handle = w.HANDLE(kernel.GlobalAlloc(0x42, len(data)))
                    try:
                        pointer = kernel.GlobalLock(handle)
                        if not pointer:
                            raise Refused("UNAVAILABLE")
                        try:
                            c.memmove(pointer, data, len(data))
                        finally:
                            kernel.GlobalUnlock(handle)
                        if not ui.EmptyClipboard() or not ui.SetClipboardData(fmt, handle):
                            raise Refused("BUSY")
                        handle = None  # Ownership passed to Windows.
                    finally:
                        if handle:
                            kernel.GlobalFree(handle)
                finally:
                    ui.CloseClipboard()
            finally:
                ui.DestroyWindow(w.HWND(window))

    def read(self, scope, ctx):
        if sys.platform != "win32":
            return {"text": native.clipboard(ctx)}
        data = self._exchange(13)
        return {"text": data[:len(data) // 2 * 2].decode("utf-16-le", "replace").split("\0", 1)[0]}

    def write(self, scope, ctx, text):
        if not isinstance(text, str) or "\0" in text:
            raise Refused("INVALID_ARGUMENT")
        if sys.platform == "win32":
            self._exchange(13, (text + "\0").encode("utf-16-le"))
        else:
            native.clipboard(ctx, value=text)
        return {}

    def image(self, scope, ctx, png):
        from PIL import Image

        target = BytesIO()
        with Image.open(BytesIO(b64decode(png, validate=True)), formats=["PNG"]) as img:
            if img.width * img.height > 1024**2:
                raise Refused("TOO_LARGE")
            if sys.platform == "win32":
                img.convert("RGB").save(target, format="BMP")
            else:
                img.save(target, format="PNG")
        if sys.platform == "win32":
            self._exchange(8, target.getvalue()[14:])
        else:
            native.clipboard(ctx, image=True, value=target.getvalue())
        return {}

    def paste(self, scope, ctx):
        from PIL import Image
        from PIL.BmpImagePlugin import DibImageFile

        target = BytesIO()
        image = (DibImageFile(BytesIO(self._exchange(8))) if sys.platform == "win32" else
                 Image.open(BytesIO(native.clipboard(ctx, image=True)), formats=["PNG", "TIFF"]))
        with image as img:
            if img.width * img.height > 1024**2:
                raise Refused("TOO_LARGE")
            img.save(target, format="PNG")
        return {"png": b64encode(target.getvalue()).decode()}


class Opener(Service):
    def _open(self, target):
        if sys.platform == "win32":
            os.startfile(target)
        else:
            subprocess.Popen(["/usr/bin/open" if sys.platform == "darwin" else "/usr/bin/xdg-open", target])
        return {}

    def open(self, scope, ctx):
        target = self.setting(scope)["url"]
        parts = urlsplit(target)
        if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                or "\\" in target or any(c.isspace() for c in target)):
            raise Refused("INVALID_TARGET")
        return self._open(target)

    def reveal(self, scope, ctx):
        target = child(self.config.root, self.setting(scope)["path"])
        if not target.exists():
            raise Refused("NOT_FOUND")
        if sys.platform == "win32":
            subprocess.Popen([os.path.join(os.environ["SystemRoot"], "explorer.exe"), "/select,", str(target)])
        elif sys.platform == "darwin":
            subprocess.Popen(["/usr/bin/open", "-R", target])
        else:
            return self._open(str(target.parent))
        return {}


def _geometry(scope, ctx):
    if not ctx.window or ctx.window.label != scope:
        raise Refused("WRONG_WINDOW")
    monitor = ctx.window.current_monitor().result(timeout=5)
    if not monitor or not monitor.get("workArea"):
        raise Refused("UNAVAILABLE")
    bounds = monitor["workArea"]
    return bounds["position"], bounds["size"]


class Positioner(Service):
    def position(self, scope, ctx, horizontal, vertical, relative=None):
        start, area = _geometry(scope, ctx)
        size = ctx.window.outer_size().result(timeout=5)
        if relative is None:
            relative = {**start, **area}
        if (not isinstance(relative, dict) or set(relative) != {"x", "y", "width", "height"}
                or any(type(n) is not int or abs(n) >= 2**31 for n in relative.values())
                or min(relative["width"], relative["height"]) < 0):
            raise Refused("INVALID_ARGUMENT")

        def align(axis, dimension, fraction):
            coordinate = relative[axis] + round((relative[dimension] - size[dimension]) * fraction)
            maximum = start[axis] + max(0, area[dimension] - size[dimension])
            return min(max(coordinate, start[axis]), maximum)

        x = align("x", "width", {"left": 0, "center": .5, "right": 1}[horizontal])
        y = align("y", "height", {"top": 0, "center": .5, "bottom": 1}[vertical])
        ctx.window.set_position(x, y).result(timeout=5)
        return {"x": x, "y": y}


class WindowState(Service):
    def save(self, scope, ctx):
        origin, _ = _geometry(scope, ctx)
        pos = ctx.window.outer_position().result(timeout=5)
        size = ctx.window.outer_size().result(timeout=5)
        maximized = ctx.window.is_maximized().result(timeout=5)
        path = self.directory(scope) / "geometry.json"
        if maximized and path.is_file():
            state = json.loads(path.read_bytes())
            state["maximized"] = True
        else:
            state = dict(x=pos["x"] - origin["x"], y=pos["y"] - origin["y"], maximized=maximized, **size)
        atomic(path, json.dumps(state).encode())
        return {}

    def restore(self, scope, ctx):
        origin, area = _geometry(scope, ctx)
        state = json.loads((self.directory(scope) / "geometry.json").read_bytes())
        width = min(max(1, int(state["width"])), area["width"])
        height = min(max(1, int(state["height"])), area["height"])
        x = origin["x"] + min(max(0, int(state["x"])), area["width"] - width)
        y = origin["y"] + min(max(0, int(state["y"])), area["height"] - height)
        if ctx.window.is_maximized().result(timeout=5):
            ctx.window.unmaximize().result(timeout=5)
        ctx.window.set_outer_size(width, height).result(timeout=5)
        ctx.window.set_position(x, y).result(timeout=5)
        maximized = state.get("maximized") is True
        if maximized:
            ctx.window.maximize().result(timeout=5)
        return {"x": x, "y": y, "width": width, "height": height, "maximized": maximized}
