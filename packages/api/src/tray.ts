import { invoke } from "./core.js";

async function trayAction(action: "open" | "dismiss" | "exit"): Promise<void> {
  await invoke("serpens.tray.action", { action });
}

export const restoreMainWindow = () => trayAction("open");
export const dismissMenu = () => trayAction("dismiss");
export const exitApp = () => trayAction("exit");
