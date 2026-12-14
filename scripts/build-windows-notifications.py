"""Prepare a fresh disposable Vue or React starter with local preview packages already installed."""

import argparse
from pathlib import Path
import subprocess
from uuid import uuid4

FRONTEND = """
import { getCurrentWindow } from "@serpens-app/api/window"
import { onOpen } from "@serpens-app/api/activation"
import { register } from "@serpens-app/plugin-global-shortcut"
import { sendNotification, onAction, cancelNotification, permissionStatus } from "@serpens-app/plugin-notifications"

const view = getCurrentWindow()
const records: object[] = []
async function record(item: object) {
  records.push(item)
  await view.setTitle(JSON.stringify(records))
}
async function start() {
  const category = "reminder"
  const send = (id: string) => sendNotification({
    category, id, title: "Serpens " + id, body: "Test <&> 消息", icon: "bell", action: "open",
  })
  await register("restore", async () => {
    const id = crypto.randomUUID()
    const first = await send(id)
    const second = await send(id)
    const cancel = await cancelNotification(category, id)
    const ids = [crypto.randomUUID(), crypto.randomUUID(), crypto.randomUUID()]
    const states = []
    for (const key of ids) states.push(await send(key))
    await record({first, second, cancel, states, ids, permission: await permissionStatus(category)})
  })
  await onAction(category, record)
  await onOpen("url", "open-note", record)
  await onOpen("file", "note", async e => {
    await record(e)
    await view.minimize()
  })
}
void start().catch(error => record({error: String(error)}))
"""

CONFIG = """
[app.activation]
single_instance = true
[[build.file_associations]]
id = "note"
extensions = ["{package}"]
name = "Serpens test"
icon = "icons/serpens.ico"
mime = "application/x-test"
[[build.protocols]]
id = "open-note"
schemes = ["{package}"]
hosts = ["open"]
paths = ["/view"]
[build.windows.installer]
languages = ["en-US", "zh-CN"]
install_mode = "both"
[build.license]
default = "terms.txt"
require_acceptance = true
[plugins.shortcuts]
enabled = true
distribution = "serpens-global-shortcut"
[plugins.shortcuts.options.bindings]
restore = "Ctrl+Alt+Shift+F8"
[plugins.notifications]
enabled = true
distribution = "serpens-notifications"
[plugins.notifications.options]
quiet = true
per_minute = 60
[plugins.notifications.options.icons]
bell = "sdk/serpens.png"
[plugins.notifications.options.categories.reminder]
actions = ["open"]
icons = ["bell"]
"""


def build(root, first):
    project = root / "src-serpens"
    manifest = project / "serpens.toml"
    marker = root / "test-package.txt"
    if not marker.exists():
        original = manifest.read_text(encoding="utf-8")
        assert "[plugins." not in original and "[app.activation]" not in original
        package = "sp-notify-" + uuid4().hex[:10]
        marker.write_text(package)
        entry = next((root / "src").glob("main.ts*"))
        with entry.open("a", encoding="utf-8") as stream:
            stream.write(FRONTEND)
        grants = {"serpens:open-file": ["note"], "serpens:open-url": ["open-note"],
                  "serpens:window-control": ["set-title", "minimize"],
                  "shortcuts:register": ["restore"], "shortcuts:listen": ["restore"]}
        grants.update({"notifications:" + key: ["reminder"] for key in ("status", "send", "cancel", "listen")})
        with (project / "capabilities.toml").open("a", encoding="utf-8") as stream:
            for permission, actions in grants.items():
                stream.write(f'\n[[capabilities.grants]]\npermission = "{permission}"\nallow = {actions!r}\n')
        (project / "terms.txt").write_bytes(b"test terms")
        original = original.replace("[app]", "[app]\nminimize_to_tray = true").replace(root.name, package)
        (root / "test-config.txt").write_text(original + CONFIG.format(package=package), encoding="utf-8")
    original = (root / "test-config.txt").read_text(encoding="utf-8")
    modes = ["brownfield", "isolation"]
    if first == "isolation":
        modes.reverse()
    for index, mode in enumerate(modes, 1):
        manifest.write_text(original.replace("0.1.0", f"0.{index}.0"), encoding="utf-8")
        subprocess.run(["npm.cmd", "run", "serpens", "--", "build", "--mode", mode, "--format", "installer",
                        "--output", str(root / "out")], cwd=root, check=True, timeout=300)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("starter", type=Path)
    parser.add_argument("--first", choices=["brownfield", "isolation"], default="brownfield")
    args = parser.parse_args()
    build(args.starter.resolve(), args.first)
