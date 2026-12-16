"""Exercise the installed Windows shell handlers in a disposable, uniquely named app."""

import ctypes as c
from ctypes import wintypes as w
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from uuid import uuid4
import winreg

from serpens.scaffold import create_project


class ShellInfo(c.Structure):
    _fields_ = [
        ("size", w.DWORD), ("mask", w.ULONG), ("hwnd", w.HWND), ("verb", w.LPCWSTR),
        ("file", w.LPCWSTR), ("parameters", w.LPCWSTR), ("directory", w.LPCWSTR),
        ("show", c.c_int), ("instance", w.HINSTANCE), ("items", c.c_void_p),
        ("class_name", w.LPCWSTR), ("key", w.HKEY), ("hotkey", w.DWORD),
        ("icon", w.HANDLE), ("process", w.HANDLE),
    ]


def shell_open(value, prog=None):
    info = ShellInfo()
    info.size = c.sizeof(info)
    info.mask = 0x40 | 0x100 | 0x400 | int(bool(prog))  # Process, synchronous shell dispatch, no UI, class.
    info.verb = "open"
    info.file = str(value)
    info.class_name = prog
    info.show = 1
    if not c.windll.shell32.ShellExecuteExW(c.byref(info)):
        raise c.WinError()
    assert info.process
    return w.HANDLE(info.process)


def read(path, name=""):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
        return winreg.QueryValueEx(key, name)[0]


def exists(path):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path):
            return True
    except FileNotFoundError:
        return False


def find(pid, count, visible):
    user = c.windll.user32
    results = []

    @c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def check(hwnd, _):
        current = w.DWORD()
        user.GetWindowThreadProcessId(hwnd, c.byref(current))
        if pid == current.value and bool(user.IsWindowVisible(hwnd)) == visible:
            text = c.create_unicode_buffer(16384)
            user.GetWindowTextW(hwnd, text, len(text))
            if text.value.startswith("[{"):
                events = json.loads(text.value)
                if len(events) == count:
                    results.append((hwnd, events))
        return True

    for _ in range(250):
        user.EnumWindows(check, 0)
        if results:
            return results[0]
        time.sleep(0.05)
    raise TimeoutError(f"Expected {count} activation events, visible={visible}")


def exercise(base, package, mode, root):
    suffix = package if mode == "brownfield" else package + "-v2"
    prog = f"Serpens.{package}.note"
    registration = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{package}"
    classes = r"Software\Classes"
    scheme = classes + "\\" + suffix
    extension = classes + "\\." + suffix
    file = base / f"测试 文档.v2.{suffix}"
    file.write_text("test", encoding="utf-8")
    handle = hwnd = None
    kernel = c.windll.kernel32
    try:
        active = Path(read(registration, "BundleDirectory"))
        assert active.parent == root / "versions"
        assert read(extension + r"\OpenWithProgids", prog) is None
        assert str(active) in read(scheme + r"\shell\open\command")
        assert str(active) in read(classes + "\\" + prog + r"\DefaultIcon")
        assert read(scheme, "URL Protocol") == ""
        handle = shell_open(file, prog)
        pid = kernel.GetProcessId(handle)
        hwnd, first = find(pid, 1, False)
        assert first[0]["value"] == str(file) and first[0]["route"] == "note"
        uri = f"{suffix}://open/view?q=%E4%B8%AD%20a"
        second = shell_open(uri)
        try:
            assert kernel.WaitForSingleObject(second, 10000) == 0
            status = w.DWORD()
            assert kernel.GetExitCodeProcess(second, c.byref(status)) and status.value == 0, status.value
        finally:
            kernel.CloseHandle(second)
        restored, pair = find(pid, 2, True)
        assert restored == hwnd and pair[1]["value"] == uri and pair[1]["route"] == "open-note"
        cmd = [str(active / "runtime/python.exe"), "-I", "-B", str(active / "launch.py"), "--serpens-open"]
        for bad in [["url", "--doctor"], ["url", uri, "--verify"], ["file", "--report"]]:
            assert subprocess.run(cmd + bad, timeout=10).returncode == 10
        processes = [subprocess.Popen(cmd + ["file", str(file), str(file)]) for _ in range(2)]
        assert [p.wait(timeout=15) for p in processes] == [0, 0]
        _, events = find(pid, 6, True)
        assert len({event["requestId"] for event in events}) == 6
        assert all(event["value"] == str(file) for event in events[2:])
        print(mode, "shell file + URL, tray restore, concurrent batches and argument isolation passed")
    finally:
        if handle:
            if hwnd:
                c.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)
            kernel.WaitForSingleObject(handle, 5000)
            kernel.CloseHandle(handle)


def verify(base):
    package = "sp-act-" + uuid4().hex[:10]
    root = base / f"安装 空间 {package}"
    registration = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{package}"
    classes = r"Software\Classes"
    prog = classes + "\\Serpens." + package + ".note"
    old_url, new_url = (classes + "\\" + name for name in (package, package + "-v2"))
    old_ext, new_ext = (classes + "\\." + name for name in (package, package + "-v2"))
    managed = (registration, old_url, new_url, old_ext, new_ext, prog)
    assert not root.exists() and not any(map(exists, managed))
    output = base / (package + "-pack")
    subprocess.run(["uv", "build", "--wheel", "--no-sources", "--out-dir", output], check=True)
    wheel, = output.glob("*.whl")
    project = create_project(base / package, template="vanilla", desktop_only=False,
                             framework_wheel=wheel, npm_cli=None) / "src-serpens"
    subprocess.run(["uv", "sync", "--directory", project], check=True)
    settings = project / "serpens.toml"
    original = settings.read_text(encoding="utf-8").replace("[app]", "[app]\nminimize_to_tray = true")
    with (project / "capabilities.toml").open("a", encoding="utf-8") as stream:
        stream.write("""
[[capabilities.grants]]
permission = "serpens:open-file"
allow = ["note"]
[[capabilities.grants]]
permission = "serpens:open-url"
allow = ["open-note"]
[[capabilities.grants]]
permission = "serpens:window-control"
allow = ["set-title", "minimize"]
""")
    with (project / "sdk/desktop.js").open("a", encoding="utf-8") as stream:
        stream.write("""
const received = [];
const control = (action, value="") => window.serpens.invoke("serpens.window.control",{action, value});
const record = async (event) => {
  received.push(event);
  await control("set-title", JSON.stringify(received));
  if (received.length === 1) await control("minimize");
};
await window.serpens.listen("serpens.activation.file", {route:"note"}, record);
await window.serpens.listen("serpens.activation.url", {route:"open-note"}, record);
""")
    try:
        for mode in ("brownfield", "isolation"):
            suffix = package if mode == "brownfield" else package + "-v2"
            version = "0.1.0" if mode == "brownfield" else "0.2.0"
            settings.write_text(original.replace('version = "0.1.0"', f'version = "{version}"') + f"""
[app.activation]
single_instance = true
[[build.file_associations]]
id = "note"
extensions = ["{suffix}"]
name = "测试文件"
icon = "icons/serpens.ico"
mime = "application/x-test"
[[build.protocols]]
id = "open-note"
schemes = ["{suffix}"]
hosts = ["open"]
paths = ["/view"]
""", encoding="utf-8")
            subprocess.run([project / ".venv/Scripts/python.exe", "-I", "-m", "serpens", "build", "--mode", mode,
                            "--project", project, "--output", output, "--format", "installer"], check=True)
            setup = output / f"{package}-{version}-{mode}-setup.exe"
            cmd = f'"{setup}" /S /D={root}'
            if mode == "isolation":
                before = read(registration, "BundleDirectory")
                old_command = read(old_url + r"\shell\open\command")
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, new_url) as key:
                    winreg.SetValueEx(key, "TestOwner", 0, winreg.REG_SZ, package)
                try:
                    assert subprocess.run(cmd, timeout=120).returncode == 3
                    assert read(registration, "BundleDirectory") == before
                    assert read(old_url + r"\shell\open\command") == old_command
                    assert read(new_url, "TestOwner") == package
                    print("conflicting scheme preserved the old version and its registration")
                finally:
                    if read(new_url, "TestOwner") == package:
                        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, new_url)
            subprocess.run(cmd, check=True, timeout=120)
            if mode == "isolation":
                assert not exists(old_url) and not exists(old_ext)
            exercise(base, package, mode, root)
    finally:
        if (root / "Uninstall.exe").exists() and Path(read(registration, "InstallLocation")) == root:
            copy = base / f"remove-{package}.exe"
            shutil.copyfile(root / "Uninstall.exe", copy)
            subprocess.run(f'"{copy}" /S _?={root}', check=True, timeout=60)
    assert not any(map(exists, managed))
    assert not root.exists()
    print("upgrade and uninstall cleanup passed")


if __name__ == "__main__":
    artifacts = Path(".artifacts").resolve()
    artifacts.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="activation-", dir=artifacts) as temp:
        verify(Path(temp))
