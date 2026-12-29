import { readFileSync, renameSync, writeFileSync } from "node:fs";

export type Bounds = { x?: number; y?: number; width: number; height: number };
export type Kept = {
  /** What the page keeps in the browser belongs to its address, so the port stays the same. */
  port?: number;
  bounds?: Bounds;
  maximized?: boolean;
  language?: string;
  notifications?: boolean;
  shortcut?: boolean;
};

/** What the app remembers between starts, in one small file. */
export class Store {
  private kept: Kept;

  constructor(private readonly path: string) {
    try {
      const read: unknown = JSON.parse(readFileSync(path, "utf8"));
      this.kept = read && typeof read === "object" ? read : {};
    } catch { this.kept = {}; }
  }

  get<Name extends keyof Kept>(name: Name): Kept[Name] { return this.kept[name]; }

  set(values: Kept): void {
    this.kept = { ...this.kept, ...values };
    const next = `${this.path}.new`;
    writeFileSync(next, JSON.stringify(this.kept, null, 2));
    renameSync(next, this.path);
  }
}
