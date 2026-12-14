"""Platform-independent validation for installer options and local license resources."""

from dataclasses import dataclass, field
from pathlib import Path
import re


# NSIS language file name and Windows language ID.
LANGUAGES = {"en-US": ("English", 1033), "zh-CN": ("SimpChinese", 2052)}
MESSAGES = {
    "start": ("Start menu shortcut", "创建开始菜单快捷方式"),
    "desktop": ("Desktop shortcut", "创建桌面快捷方式"),
    "files": ("Application files", "应用程序文件"),
    "launch": ("Launch", "启动"),
    "shortcut_error": ("Could not update the shortcut. Run the installer again to retry.", "更新快捷方式失败，请重新运行安装程序。"),
    "directory_error": ("Uninstall the existing application before changing its installation directory.",
                        "更改安装目录前请先卸载现有应用。"),
    "runtime_error": ("Could not access or install the WebView2 Evergreen Runtime. Check your connection and retry.",
                      "无法访问或安装 WebView2 Evergreen 运行时，请检查网络连接并重试。"),
    "extract_error": ("Could not extract all application files.", "无法解压全部应用程序文件。"),
    "active_error": ("The active installation could not access or install the WebView2 Evergreen Runtime.",
                     "当前版本无法访问或安装 WebView2 Evergreen 运行时。"),
    "register_error": ("Could not register the installation.", "无法写入安装记录。"),
    "scope": ("Install for the current user? Choose No to install for all users (administrator required).",
              "仅为当前用户安装吗？选择“否”将为所有用户安装（需要管理员权限）。"),
    "conflict": ("Another installation scope is active. Uninstall it before changing scope.",
                 "应用已安装在其他范围，请先卸载再切换安装范围。"),
    "elevation": ("Run the installer interactively to approve installation for all users.",
                  "请以交互方式运行安装程序，批准为所有用户安装。"),
    "consent": ("The license needs your approval. Run the installer interactively.",
                "需要您同意许可协议，请以交互方式运行安装程序。"),
}


def _line(value):
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= 300
            and not any(ord(c) < 32 for c in value) and "${" not in value)


@dataclass(frozen=True)
class WindowsInstaller:
    languages: tuple[str, ...] = ("en-US",)
    default_language: str = "en-US"
    show_language_selector: bool = False
    install_mode: str = "currentUser"
    translations: dict = field(default_factory=dict, hash=False)

    @classmethod
    def load(cls, table):
        if not isinstance(table, dict) or table.keys() - cls.__annotations__.keys():
            raise ValueError("Invalid build.windows.installer setting")
        languages = table.get("languages", ["en-US"])
        if (not isinstance(languages, list) or not languages
                or any(not isinstance(lang, str) or lang not in LANGUAGES for lang in languages)
                or len(set(languages)) != len(languages)):
            raise ValueError("Expected unique supported installer languages")
        default = table.get("default_language", languages[0])
        selector = table.get("show_language_selector", False)
        mode = table.get("install_mode", "currentUser")
        if default not in languages or type(selector) is not bool:
            raise ValueError("Invalid installer default_language or show_language_selector")
        if mode not in ("currentUser", "perMachine", "both"):
            raise ValueError("Invalid installer install_mode")
        translations = table.get("translations", {})
        if not isinstance(translations, dict) or translations.keys() - set(languages):
            raise ValueError("Invalid installer translation language")
        for messages in translations.values():
            if (not isinstance(messages, dict) or messages.keys() - MESSAGES.keys()
                    or not all(map(_line, messages.values()))):
                raise ValueError("Invalid installer translation")
        return cls(tuple(languages), default, selector, mode, translations)


@dataclass(frozen=True)
class License:
    default: str
    localized: dict = field(default_factory=dict, hash=False)
    require_acceptance: bool = False
    version: str = ""

    @classmethod
    def load(cls, table, root=None):
        if (not isinstance(table, dict) or table.keys() - cls.__annotations__.keys()
                or not isinstance(table.get("localized", {}), dict) or "default" not in table
                or type(table.get("require_acceptance", False)) is not bool):
            raise ValueError("Invalid build.license setting")
        if "version" in table and (not isinstance(table["version"], str)
                                   or not re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", table["version"])):
            raise ValueError("Invalid build.license.version")
        result = cls(**table)
        if result.localized.keys() - LANGUAGES.keys():
            raise ValueError("Unsupported build.license language")
        for name in (result.default, *result.localized.values()):
            if not _line(name) or Path(name).anchor or ".." in Path(name).parts:
                raise ValueError("Expected project-relative license path")
            if root is not None:
                result.read(root, name)
        return result

    @staticmethod
    def read(root, name):
        try:
            path = (root / name).resolve(strict=True)
            if path.is_relative_to(root.resolve()) and path.is_file():
                raw = path.read_bytes()
                text = raw.decode("utf-8-sig")
                if text.strip() and "\0" not in text:
                    return raw, text
        except (OSError, UnicodeError, RuntimeError) as error:
            raise ValueError(f"Cannot read UTF-8 license {name}") from error
        raise ValueError(f"Expected a nonempty UTF-8 license file inside the project: {name}")
