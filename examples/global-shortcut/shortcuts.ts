import { isSerpens } from "@serpens-app/api/core";
import { getCurrentWindow } from "@serpens-app/api/window";
import { register, unregisterAll } from "@serpens-app/plugin-global-shortcut";

const current = getCurrentWindow();

export async function startShortcuts() {
  if (!isSerpens() || await current.label() !== "main") return;

  await register("restore", async () => {
    await current.unminimize();
    await current.setFocus();
  });
}

// Call when disabling shortcuts without navigating away.
export const stopShortcuts = unregisterAll;
