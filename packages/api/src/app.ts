import { invoke } from "./core.js";
import {desktop} from "./desktop.js";
import {Image} from "./image.js";

export const getName = () => invoke<string>("serpens.app.info", { field: "name" });
export const getVersion = () => invoke<string>("serpens.app.info", { field: "version" });
export const getIdentifier = () => invoke<string>("serpens.app.info", { field: "identifier" });
export const getSerpensVersion = () => invoke<string>("serpens.app.info", {field: "framework-version"});
export const getBundleType = () => invoke<string>("serpens.app.info", {field: "bundle-type"});
export const supportsMultipleWindows = () => invoke<boolean>("serpens.app.info", {field: "supports-multiple-windows"});
const control = (action: string, value = {}) => desktop<boolean>("serpens.app.control", {action, value});
export const fetchProfileIdentifiers = () => desktop<string[]>("serpens.app.control", {action: "profiles", value: {}});
export const clearProfile = (id?: string) => control("clear-profile", {id});
/** Only the current host-owned store is exposed. Removing it clears site data. */
export const fetchDataStoreIdentifiers = fetchProfileIdentifiers;
export const removeProfile = (id: string) => clearProfile(id);
export const removeDataStore = removeProfile;
export async function defaultWindowIcon() {
  const data = await invoke<string>("serpens.app.info", {field: "default-icon"});
  return data ? Image.fromBytes(Uint8Array.from(atob(data), ch => ch.charCodeAt(0))) : null;
}
export const show = () => control("show");
export const hide = () => control("hide");
export const exit = () => control("exit");
export const setTheme = (theme: "dark" | "light" | "system") => control("set-theme", {theme});
export const setDockVisibility = (visible: boolean) => control("set-dock-visibility", {visible});
