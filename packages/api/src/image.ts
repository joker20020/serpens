import { Binary, invoke } from "./core.js";

export function transformImage(value: Image | string | Uint8Array | ArrayBuffer | number[]) {
  if (value instanceof Image) return Promise.resolve(value);
  return typeof value === "string" ? Image.fromPath(value) : Image.fromBytes(value);
}

export class Image extends Binary {
  private static async decode(buffer: Binary, dimensions = {}) {
    try {
      const handle = buffer.rid;
      await invoke("serpens.resource", {action: "image", options: {handle, ...dimensions}});
      return new Image(handle);
    } catch (error) {
      await buffer.close().catch(() => {});
      throw error;
    }
  }
  static async new(rgba: Uint8Array | ArrayBuffer | number[], width: number, height: number) {
    return Image.decode(await Binary.fromBytes(rgba), {width, height});
  }
  static async fromBytes(bytes: Uint8Array | ArrayBuffer | number[]) {
    return Image.decode(await Binary.fromBytes(bytes));
  }
  static async fromPath(name: string) {
    return Image.decode(await Binary.fromPath(name));
  }
  rgba() { return this.bytes(); }
  async size() {
    const info = await invoke<{size: {width: number; height: number}}>("serpens.resource",
      {action: "size", options: {handle: this.rid}});
    return info.size;
  }
}
