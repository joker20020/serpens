import { invoke } from "./core.js";

export const getName = () => invoke<string>("serpens.app.info", { field: "name" });
export const getVersion = () => invoke<string>("serpens.app.info", { field: "version" });
export const getIdentifier = () => invoke<string>("serpens.app.info", { field: "identifier" });
