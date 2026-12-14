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
export const appLocalDataDir = () => directory("app-local-data");
export const cacheDir = () => directory("cache");
export const configDir = () => directory("config");
export const dataDir = () => directory("data");
export const executableDir = () => directory("executable");
export const fontDir = () => directory("fonts");
export const homeDir = () => directory("home");
export const localDataDir = () => directory("local-data");
export const pictureDir = () => directory("pictures");
export const publicDir = () => directory("public");
export const resourceDir = () => directory("resources");
export const runtimeDir = () => directory("runtime");
export const templateDir = () => directory("templates");
export const appLogDir = () => directory("app-log");
export const tempDir = () => directory("temp");

function operation<T = string>(action: string, ...paths: string[]) {
  return invoke<T>("serpens.path.operation", {action, paths});
}

export const sep = () => operation("sep", "");
export const delimiter = () => operation("delimiter", "");
export const resolve = (...paths: string[]) => operation("resolve", ...paths);
export const normalize = (path: string) => operation("normalize", path);
export const join = (...paths: string[]) => operation("join", ...paths);
export const dirname = (path: string) => operation("dirname", path);
export const extname = (path: string) => operation("extname", path);
export const basename = (path: string) => operation("basename", path);
export const isAbsolute = (path: string) => operation<boolean>("isAbsolute", path);
export const resolveResource = (name: string) => invoke<string>("serpens.asset", {name, operation: "resolve"});
export const resolveExternalBin = (name: string) => invoke<string>("serpens.asset", {name, operation: "external"});
