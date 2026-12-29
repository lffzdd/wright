/** Has the packaged app start the Wright of this checkout, for trying the app without packaging Python. */
import { existsSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const root = join(import.meta.dirname, "..");
const program = join(root, "..", ".venv", process.platform === "win32" ? "Scripts/wright.exe" : "bin/wright");
if (!existsSync(program)) throw new Error("Run `uv sync` in the root of the repository first.");
const out = join(root, "runtime", process.arch);
rmSync(out, { recursive: true, force: true });
mkdirSync(out, { recursive: true });
writeFileSync(join(out, "runtime.json"), JSON.stringify({ program }));
