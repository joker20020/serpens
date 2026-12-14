import { invoke } from "./core.js";

export async function desktop<T>(channel: string, args: object): Promise<T> {
  const result = await invoke<T | {error: string}>(channel, args);
  if (result && typeof result === "object" && "error" in result) throw new Error(result.error);
  return result as T;
}
