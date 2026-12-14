import { getCurrentWindow } from "@serpens-app/api/window";
import { restoreMainWindow, dismissMenu, exitApp } from "@serpens-app/api/tray";
import { isSerpens } from "@serpens-app/api/core";
import "./tray.css";

const root = document.querySelector<HTMLDivElement>("#app")!;
const current = getCurrentWindow();
const popup = isSerpens() && await current.label() === "popup";

function button(text: string, run: () => Promise<void>) {
  const element = document.createElement("button");
  element.textContent = text;
  element.addEventListener("click", () => run().catch(report));
  root.append(element);
}

function report(error: unknown) {
  status.textContent = String(error);
}

const status = document.createElement("output");
status.setAttribute("aria-live", "polite");

if (popup) {
  root.classList.add("popup");
  button("打开主窗口", restoreMainWindow);
  button("收起菜单", dismissMenu);
  button("退出应用", exitApp);
  window.addEventListener("keydown", event => {
    if (event.key === "Escape") void dismissMenu().catch(report);
  });
  window.addEventListener("focus", () => root.querySelector("button")?.focus());
} else if (isSerpens()) {
  const title = document.createElement("header");
  title.textContent = "Serpens · 自定义标题栏";
  title.addEventListener("mousedown", event => {
    if (event.button === 0) void current.startDragging().catch(report);
  });
  root.append(title);
  button("最小化到托盘", current.minimize);
  button("切换最大化", current.toggleMaximize);
  button("关闭应用", current.close);
} else {
  status.textContent = "请在 Serpens 桌面窗口中打开示例。";
}
root.append(status);
