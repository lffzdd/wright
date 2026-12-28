/**
 * Builds the app and its installers into `release/`.
 *   node scripts/package.mjs [--dir] [--local] [arch…]
 * `--dir` stops at the app itself. `--local` starts the Wright of this checkout instead of packaging one.
 * Signed where a certificate is given: CSC_LINK and CSC_KEY_PASSWORD (WIN_CSC_… on Windows), and for
 * macOS APPLE_ID, APPLE_APP_SPECIFIC_PASSWORD and APPLE_TEAM_ID to have it notarized.
 */
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const desktop = join(import.meta.dirname, "..");
const flags = new Set(process.argv.slice(2).filter((item) => item.startsWith("--")));
const chosen = process.argv.slice(2).filter((item) => !item.startsWith("--"));
const arches = chosen.length ? chosen : [process.arch];

const env = { ...process.env };
// A secret that is not set reaches a workflow as an empty text.
for (const [name, value] of Object.entries(env)) if (/^(WIN_)?CSC_|^APPLE_/.test(name) && !value) delete env[name];
const node = (...args) => execFileSync(process.execPath, args, { cwd: desktop, env, stdio: "inherit" });

node("scripts/build.mjs");
node(flags.has("--local") ? "scripts/local-runtime.mjs" : "scripts/runtime.mjs", ...arches);
const version = /__version__ = "(.+)"/.exec(readFileSync(join(desktop, "..", "src", "wright", "__init__.py"), "utf8"))[1];
const options = ["--publish", "never", `-c.extraMetadata.version=${version}`, ...arches.map((arch) => `--${arch}`)];
if (flags.has("--dir")) options.push("--dir");
// Signed for this Mac alone; macOS starts no app without any signature, nor shows its notifications.
if (process.platform === "darwin" && !env.CSC_LINK && !env.CSC_NAME) options.push("-c.mac.identity=-", "-c.mac.notarize=false");
node("node_modules/electron-builder/cli.js", ...options);
