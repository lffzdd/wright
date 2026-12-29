import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

export type Command = { program: string; args: string[]; env?: NodeJS.ProcessEnv };

/**
 * What starts Wright. Everything the app knows of it is this command and the page it serves,
 * so it can be written in any language.
 */
export function wrightCommand(resources: string, checkout: string | null): Command {
  const chosen = process.env.WRIGHT_DESKTOP_COMMAND;
  if (chosen) return { program: chosen, args: [] };
  // Written by the build: the program inside the app, or the source folder it was built from.
  const written = join(resources, "runtime.json");
  if (existsSync(written)) {
    const { program, args = [], env } = JSON.parse(readFileSync(written, "utf8")) as Partial<Command>;
    if (program) return { program: program.replace("{resources}", resources), args, env };
  }
  if (checkout) {
    const program = join(checkout, ".venv", process.platform === "win32" ? "Scripts/wright.exe" : "bin/wright");
    if (existsSync(program)) return { program, args: [] };
  }
  return { program: "wright", args: [] };
}
