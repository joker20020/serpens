"""Run with the disposable project's Python on a Windows test desktop."""

import ctypes as c
from ctypes import wintypes as w
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
import winreg
from xml.etree import ElementTree as ET

from winrt.windows.ui.notifications import ToastNotificationManager as Manager

from serpens.notification_identity import scheme

helpers = runpy.run_path(str(Path(__file__).with_name("verify-windows-activation.py")))
read, exists, find, shell_open = (helpers[k] for k in ("read", "exists", "find", "shell_open"))
kernel, user = c.windll.kernel32, c.windll.user32


def hotkey():
    # Send one real chord only while this process owns the foreground.
    import tkinter as tk
    test = tk.Tk()
    test.title("Serpens shortcut test")
    test.geometry("320x80")
    test.attributes("-topmost", True)
    user.GetForegroundWindow.restype = w.HWND
    try:
        test.update()
        test.focus_force()
        time.sleep(0.2)
        test.update()
        pid = w.DWORD()
        user.GetWindowThreadProcessId(user.GetForegroundWindow(), c.byref(pid))
        if pid.value != os.getpid():
            # Only opt-in interactive tests click the center of this blank test window.
            before, point = w.POINT(), w.POINT()
            assert user.GetCursorPos(c.byref(before))
            user.WindowFromPoint.restype = w.HWND
            try:
                assert user.SetCursorPos(test.winfo_rootx() + 120, test.winfo_rooty() + 40)
                assert user.GetCursorPos(c.byref(point))
                assert user.WindowFromPoint(point) == test.winfo_id(), "Pointer outside the test window"
                user.mouse_event(2, 0, 0, 0, 0)
                user.mouse_event(4, 0, 0, 0, 0)
            finally:
                user.SetCursorPos(before.x, before.y)
            time.sleep(0.1)
            test.update()
            user.GetWindowThreadProcessId(user.GetForegroundWindow(), c.byref(pid))
        assert pid.value == os.getpid(), "Test window could not take focus"
        keys = [0x11, 0x12, 0x10, 0x77]
        assert not any(user.GetAsyncKeyState(k) & 0x8000 for k in keys)
        for key in keys:
            user.keybd_event(key, 0, 0, 0)
        for key in reversed(keys):
            user.keybd_event(key, 0, 2, 0)
    finally:
        test.destroy()


def click(notification_id, retry=True):
    # Win+N opens the Windows 11 notification center. Only the GUID-labelled test item may be invoked.
    for key, flag in [(91, 0), (78, 0), (78, 2), (91, 2)]:
        user.keybd_event(key, 0, flag, 0)
    time.sleep(0.65)
    helper = Path(__file__).with_name("invoke-test-notification.ps1")
    result = subprocess.run(["powershell.exe", "-NoProfile", "-File", helper, notification_id],
                            timeout=15, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode == 2 and retry:
        # The panel may already have been open, in which case Win+N closed it.
        return click(notification_id, retry=False)
    if result.returncode == 2:
        raise RuntimeError("Notification center did not take focus")
    if result.returncode:
        raise RuntimeError(result.stdout.decode(errors="replace"))
    print("Invoked test notification via Windows UI Automation", flush=True)


def launches(package, ids):
    for _ in range(40):
        results = {}
        for row in Manager.history.get_history(package):
            xml = ET.fromstring(row.content.get_xml())
            title, body = xml.findall(".//text")
            assert body.text == "Test <&> 消息" and xml.find(".//image").get("src").startswith("file:")
            results[title.text.removeprefix("Serpens ")] = xml.get("launch")
        if set(results) == set(ids):
            return [results[key] for key in ids]
        time.sleep(0.1)
    raise AssertionError((len(results), len(ids)))


def forward(url, expected=0):
    handle = shell_open(url)
    try:
        assert kernel.WaitForSingleObject(handle, 10000) == 0
        status = w.DWORD()
        assert kernel.GetExitCodeProcess(handle, c.byref(status)) and status.value == expected, status.value
    finally:
        kernel.CloseHandle(handle)


def stop(handle, hwnd):
    if hwnd:
        user.PostMessageW(hwnd, 0x0010, 0, 0)
    assert kernel.WaitForSingleObject(handle, 10000) == 0
    kernel.CloseHandle(handle)


def cold(url, expected):
    handle = shell_open(url)
    hwnd = None
    try:
        hwnd, events = find(kernel.GetProcessId(handle), 1, True)
        assert all(events[0][key] == value for key, value in expected.items()), events
        time.sleep(0.2)
    finally:
        stop(handle, hwnd)


def exercise(base, package, mode):
    file = base / f"测试 文档.{package}"
    file.write_bytes(b"test")
    handle = shell_open(file, f"Serpens.{package}.note")
    hwnd = None
    try:
        pid = kernel.GetProcessId(handle)
        hwnd, events = find(pid, 1, False)
        assert events[0]["value"] == str(file)
        if "--keys" in sys.argv:
            hotkey()
        else:
            thread = user.GetWindowThreadProcessId(hwnd, None)
            assert user.PostThreadMessageW(thread, 0x0312, 1, (0x77 << 16) | 7)
            print("WM_HOTKEY delivered to the test thread", flush=True)
        _, events = find(pid, 2, False)
        result = events[-1]
        print(mode, "file, tray, shortcut", result["permission"], flush=True)
        assert result["permission"]["state"] == "granted"
        assert result["cancel"]["state"] == "cancelled"
        assert all(item["state"] == "submitted" for item in (result["first"], result["second"], *result["states"]))
        ids = list(reversed(result["ids"]))
        urls = launches(package, ids)
        for index, url in enumerate(urls[:2]):
            if "--click" in sys.argv and index == 0:
                click(ids[index])
            else:
                forward(url)
            restored, events = find(pid, 3 + index, True)
            event = events[-1]
            assert restored == hwnd and event["id"] == ids[index] and event["action"] == "open"
            assert event["category"] == "reminder" and set(event) == {"category", "id", "action", "requestId"}
            forward(url, expected=10)
        assert len({e["requestId"] for e in events if "requestId" in e}) == 3
        print(mode, "native history, replacement, cancellation, tray and foreground restore, replay denied")
    finally:
        stop(handle, hwnd)
    url = package + "://open/view"
    cold(url, {"value": url, "route": "open-note"})
    return urls[-1], {"id": ids[-1], "action": "open", "category": "reminder"}


def decline(setup, language):
    """Visit the unchecked NSIS license page and cancel without accepting it."""
    cmd = [setup, "/SERPENS-LANG=" + language, "/SERPENS-SCOPE=currentUser"]
    with subprocess.Popen(cmd) as process:
        try:
            handles = []

            @c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
            def collect(hwnd, _):
                pid = w.DWORD()
                user.GetWindowThreadProcessId(hwnd, c.byref(pid))
                if pid.value == process.pid and user.IsWindowVisible(hwnd):
                    handles.append(hwnd)
                return True

            def button(control):
                handles.clear()
                user.EnumWindows(collect, 0)
                return next((user.GetDlgItem(hwnd, control) for hwnd in handles
                             if user.GetDlgItem(hwnd, control)), None)

            for _ in range(200):
                if button(1) and user.IsWindowEnabled(button(1)):
                    break
                time.sleep(0.05)
            assert button(1) and user.IsWindowEnabled(button(1))
            user.PostMessageW(button(1), 0x00F5, 0, 0)  # BM_CLICK on Next.
            time.sleep(0.7)
            assert button(1) and not user.IsWindowEnabled(button(1)), "License should block Next"
            user.PostMessageW(button(2), 0x00F5, 0, 0)
            for _ in range(100):
                if process.poll() is not None:
                    break
                if button(6):  # Confirm cancellation if the installer asks.
                    user.PostMessageW(button(6), 0x00F5, 0, 0)
                time.sleep(0.05)
            assert process.wait(timeout=5) == 1
            print("Cancelled at unchecked license", language)
        finally:
            if process.poll() is None:
                process.terminate()


def verify(project, base):
    package = (project / "test-package.txt").read_text()
    assert package.startswith("sp-notify-") and package.isascii() and package.replace("-", "").isalnum()
    root = base / "安装 空间"
    registration = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{package}"
    identity = rf"Software\Classes\AppUserModelId\{package}"
    protocol = rf"Software\Classes\{scheme(package)}"
    link = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs" / (package + ".lnk")
    managed = [registration, identity, protocol, rf"Software\Classes\{package}", rf"Software\Classes\.{package}",
               rf"Software\Classes\Serpens.{package}.note"]
    assert not link.exists() and not any(map(exists, managed))
    previous = None
    try:
        setups = sorted((project / "out").glob(package + "-*-setup.exe"))
        assert len(setups) == 2
        for index, setup in enumerate(setups):
            language = "zh-CN" if "brownfield" in setup.name else "en-US"
            digest = hashlib.sha256(b"test terms").hexdigest()
            cmd = f'"{setup}" /S /SERPENS-LANG={language} /SERPENS-SCOPE=currentUser'
            if not index:
                if "--license" in sys.argv:
                    decline(setup, language)
                assert subprocess.run(f'"{setup}" /S', timeout=60).returncode == 11
                assert subprocess.run(cmd, timeout=60).returncode == 13
                assert not root.exists() and not any(map(exists, managed))
            else:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, registration, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.SetValueEx(key, "StartMenuShortcut", 0, winreg.REG_DWORD, 0)
            cmd += f" /SERPENS-ACCEPT-LICENSE={digest} /D={root}"
            if index:
                before = read(registration, "BundleDirectory")
                block = root / "Uninstall.previous.exe"
                with block.open("xb"):
                    pass
                try:
                    assert subprocess.run(cmd, timeout=120).returncode == 3
                    assert read(registration, "BundleDirectory") == before == read(identity, "SerpensOwner")
                    cold(package + "://open/view", {"route": "open-note"})
                finally:
                    block.unlink()
            subprocess.run(cmd, check=True, timeout=120)
            bundle = Path(read(registration, "BundleDirectory"))
            assert bundle.parent == root / "versions" and read(registration, "InstallerLanguage") == language
            assert link.exists() == (not index)
            assert read(identity, "DisplayName") == package and Path(read(identity, "IconUri")).is_file()
            assert str(bundle) in read(protocol + r"\shell\open\command")
            if previous:
                cold(*previous)
                print("old action accepted after upgrade without start menu link")
                Manager.history.clear(package)
            previous = exercise(base, package, setup.stem.split("-")[-2])
        cold(*previous)
        print("protocol and notification cold starts passed")
    finally:
        if exists(identity) and Path(read(identity, "SerpensOwner")).parent == root / "versions":
            Manager.history.clear(package)
        if (root / "Uninstall.exe").exists() and Path(read(registration, "InstallLocation")) == root:
            copy = base / "remove.exe"
            shutil.copyfile(root / "Uninstall.exe", copy)
            subprocess.run(f'"{copy}" /S _?={root}', check=True, timeout=60)
    assert not root.exists() and not link.exists() and not any(map(exists, managed))
    print("upgrade, rollback and uninstall passed")


if __name__ == "__main__":
    project = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(dir=project) as temp:
        verify(project, Path(temp))
