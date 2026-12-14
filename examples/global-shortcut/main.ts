import { getCurrentWindow } from "@serpens-app/api/window";
import { isSerpens } from "@serpens-app/api/core";
import { startShortcuts, stopShortcuts } from "./shortcuts";

const app = document.querySelector<HTMLDivElement>("#app")!;
const info = document.createElement("p");
app.append(info);
function button(text: string, onClick: () => Promise<void>) {
  const control = document.createElement("button");
  control.textContent = text;
  control.onclick = () => onClick().catch(report);
  app.append(control);
}
function report(error: unknown) {
  info.textContent = String(error);
}
async function enable() {
  await startShortcuts();
  info.textContent = "最小化后按 Ctrl + Alt + Shift + F8 恢复窗口";
}
if (isSerpens()) {
  const current = getCurrentWindow();
  button("最小化到托盘", current.minimize);
  button("注销快捷键", async () => {
    await stopShortcuts();
    info.textContent = "已注销，可从托盘恢复窗口";
  });
  button("注册快捷键", enable);
  await enable().catch(report);
} else {
  info.textContent = "请在 Windows 的 Serpens 桌面环境中运行。";
}
