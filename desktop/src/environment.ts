import { execFile } from "node:child_process";
import { userInfo } from "node:os";

const SHELL_MS = 10_000;
const MARK = "__WRIGHT_ENVIRONMENT__";

/** Reads what `env -0` printed between two marks; a shell may greet the person around them. */
export function readEnvironment(output: string): NodeJS.ProcessEnv | null {
  const start = output.indexOf(MARK);
  const end = output.lastIndexOf(MARK);
  if (start < 0 || end <= start) return null;
  const entries = output.slice(start + MARK.length, end).split("\0").flatMap((entry) => {
    const at = entry.indexOf("=");
    return at > 0 ? [[entry.slice(0, at), entry.slice(at + 1)] as const] : [];
  });
  return Object.fromEntries(entries);
}

function own(): NodeJS.ProcessEnv {
  return Object.fromEntries(Object.entries(process.env).filter(([name]) => !name.startsWith("ELECTRON_")));
}

/**
 * The environment of the person's terminal. A program opened from the Dock gets none of what the
 * shell sets up, so `node`, `git` and the like would not be found.
 */
export function terminalEnvironment(shell = process.env.SHELL || userInfo().shell || "/bin/zsh"): Promise<NodeJS.ProcessEnv> {
  if (process.platform === "win32") return Promise.resolve(own());
  const print = `printf '%s' '${MARK}'; /usr/bin/env -0; printf '%s' '${MARK}'`;
  return new Promise((resolve) => {
    const child = execFile(shell, ["-ilc", print], {
      env: { ...own(), DISABLE_AUTO_UPDATE: "true" }, timeout: SHELL_MS, killSignal: "SIGKILL", maxBuffer: 8 * 1024 * 1024,
    }, (_error, stdout) => {
      const { SHLVL: _level, DISABLE_AUTO_UPDATE: _update, ...found } = readEnvironment(stdout) ?? own();
      resolve(found);
    });
    child.stdin?.end();
  });
}
