"""One manifest source for the independent desktop wheels and native handlers."""

from dataclasses import dataclass
from importlib import import_module


@dataclass(frozen=True)
class Spec:
    module: str
    service: str
    commands: str
    event: str = ""
    platforms: tuple = ("windows", "linux", "macos")
    dependencies: tuple = ()

    def load(self):
        return getattr(import_module("." + self.module, __package__), self.service)


CATALOG = {
    "cli": Spec("launch", "CLI", "schema", "arguments"),
    "singleinstance": Spec("launch", "SingleInstance", "status", "activated"),
    "deeplink": Spec("launch", "DeepLink", "routes validate"),
    "autostart": Spec("launch", "AutoStart", "status enable disable",
                      dependencies=("pyobjc-framework-ServiceManagement>=10; sys_platform == 'darwin'",)),
    "process": Spec("launch", "Process", "exit restart"),
    "dialog": Spec("interaction", "Dialog", "open save confirm"),
    "clipboard": Spec("interaction", "Clipboard", "read write image paste",
                      dependencies=("Pillow>=11",)),
    "opener": Spec("interaction", "Opener", "open reveal"),
    "positioner": Spec("interaction", "Positioner", "position"),
    "windowstate": Spec("interaction", "WindowState", "save restore"),
    "fs": Spec("storage", "FileSystem", "read write list mkdir remove watch unwatch", "changed"),
    "persistedscope": Spec("storage", "PersistedScope", "status revoke"),
    "store": Spec("storage", "Store", "get set delete keys", "changed"),
    "sql": Spec("storage", "SQL", "execute"),
    "stronghold": Spec("storage", "Vault", "get set delete lock status"),
    "http": Spec("network", "HTTP", "get post"),
    "upload": Spec("network", "Transfer", "upload download", "progress"),
    "websocket": Spec("network", "WebSocket", "connect send receive disconnect", dependencies=("websocket-client>=1.8",)),
    "localhost": Spec("network", "Localhost", "start stop"),
    "os": Spec("system", "OS", "info"),
    "geolocation": Spec("system", "Location", "request position", dependencies=(
        "winrt-Windows.Devices.Geolocation>=4!10,<5!0; sys_platform == 'win32'",
        "winrt-Windows.Foundation>=4!10,<5!0; sys_platform == 'win32'",
        "pyobjc-framework-CoreLocation>=10; sys_platform == 'darwin'")),
    "log": Spec("system", "Log", "write"),
    "shell": Spec("system", "Shell", "run"),
}
