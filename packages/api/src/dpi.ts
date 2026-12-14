/** Native desktop operations use physical pixels. */
export const SERIALIZE_TO_IPC_FN = Symbol.for("serpens.serialize");
function ratio(scale: number) {
  if (!Number.isFinite(scale) || scale <= 0) throw new RangeError("Invalid scale factor");
  return scale;
}

export interface PositionValue {x: number; y: number}
export class PhysicalPosition implements PositionValue {
  readonly type = "Physical";
  constructor(public readonly x: number, public readonly y: number) {
    if (!Number.isFinite(x) || !Number.isFinite(y)) throw new RangeError("Invalid Position");
  }
  toLogical(scale: number): LogicalPosition {
    return new LogicalPosition(this.x / ratio(scale), this.y / scale);
  }
  round(): PhysicalPosition { return new PhysicalPosition(Math.round(this.x), Math.round(this.y)); }
  [SERIALIZE_TO_IPC_FN]() { return {x: this.x, y: this.y}; }
  toJSON() { return this[SERIALIZE_TO_IPC_FN](); }
}

export class LogicalPosition implements PositionValue {
  readonly type = "Logical";
  constructor(public readonly x: number, public readonly y: number) {
    if (!Number.isFinite(x) || !Number.isFinite(y)) throw new RangeError("Invalid Position");
  }
  toPhysical(scale: number): PhysicalPosition {
    return new PhysicalPosition(this.x * ratio(scale), this.y * scale).round();
  }
  round(): LogicalPosition { return new LogicalPosition(Math.round(this.x), Math.round(this.y)); }
  [SERIALIZE_TO_IPC_FN]() { return {x: this.x, y: this.y}; }
  toJSON() { return this[SERIALIZE_TO_IPC_FN](); }
}

export class Position {
  constructor(public readonly value: PhysicalPosition | LogicalPosition) {}
  toLogical(scale: number) { return this.value instanceof LogicalPosition ? this.value : this.value.toLogical(scale); }
  toPhysical(scale: number) { return this.value instanceof PhysicalPosition ? this.value : this.value.toPhysical(scale); }
  [SERIALIZE_TO_IPC_FN]() { return this.value.toJSON(); }
  toJSON() { return this[SERIALIZE_TO_IPC_FN](); }
}

export interface SizeValue {width: number; height: number}
export class PhysicalSize implements SizeValue {
  readonly type = "Physical";
  constructor(public readonly width: number, public readonly height: number) {
    if (!Number.isFinite(width) || !Number.isFinite(height) || width < 0 || height < 0) throw new RangeError("Invalid Size");
  }
  toLogical(scale: number): LogicalSize {
    return new LogicalSize(this.width / ratio(scale), this.height / scale);
  }
  round(): PhysicalSize { return new PhysicalSize(Math.round(this.width), Math.round(this.height)); }
  [SERIALIZE_TO_IPC_FN]() { return {width: this.width, height: this.height}; }
  toJSON() { return this[SERIALIZE_TO_IPC_FN](); }
}

export class LogicalSize implements SizeValue {
  readonly type = "Logical";
  constructor(public readonly width: number, public readonly height: number) {
    if (!Number.isFinite(width) || !Number.isFinite(height) || width < 0 || height < 0) throw new RangeError("Invalid Size");
  }
  toPhysical(scale: number): PhysicalSize {
    return new PhysicalSize(this.width * ratio(scale), this.height * scale).round();
  }
  round(): LogicalSize { return new LogicalSize(Math.round(this.width), Math.round(this.height)); }
  [SERIALIZE_TO_IPC_FN]() { return {width: this.width, height: this.height}; }
  toJSON() { return this[SERIALIZE_TO_IPC_FN](); }
}

export class Size {
  constructor(public readonly value: PhysicalSize | LogicalSize) {}
  toLogical(scale: number) { return this.value instanceof LogicalSize ? this.value : this.value.toLogical(scale); }
  toPhysical(scale: number) { return this.value instanceof PhysicalSize ? this.value : this.value.toPhysical(scale); }
  [SERIALIZE_TO_IPC_FN]() { return this.value.toJSON(); }
  toJSON() { return this[SERIALIZE_TO_IPC_FN](); }
}
