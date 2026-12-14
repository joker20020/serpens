import { requireBridge, type InvokeOptions } from "./bridge.js";

export { isSerpens, type InvokeOptions } from "./bridge.js";

/** Invoke an authorized Python command in the current window. */
export async function invoke<T = unknown>(
  command: string,
  args: object = {},
  options?: InvokeOptions,
): Promise<T> {
  return requireBridge().invoke<T>(command, args, options);
}
