import { invoke } from "./core.js";

function directory(name: string): Promise<string | null> {
  return invoke<string | null>("serpens.path.resolve", { directory: name });
}

export const appDataDir = () => directory("app-data");
export const appConfigDir = () => directory("app-config");
export const appCacheDir = () => directory("app-cache");
export const desktopDir = () => directory("desktop");
export const documentDir = () => directory("documents");
export const downloadDir = () => directory("downloads");
export const audioDir = () => directory("music");
export const videoDir = () => directory("videos");
