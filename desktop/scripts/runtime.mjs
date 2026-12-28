/**
 * Puts Python, Wright and what it needs into `runtime/<arch>`, from where the app is packaged.
 * `node scripts/runtime.mjs [arch…]`; needs uv, and for another architecture nothing else.
 */
import { execFileSync } from "node:child_process";
import { cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const PYTHON = "3.12";
const root = join(import.meta.dirname, "..", "..");
const out = join(root, "desktop", "runtime");
const windows = process.platform === "win32";
// No Intel Macs: cryptography is not published for them any more.
// What uv calls the Python to download, and the system the packages are for.
const NAMES = {
  "darwin-arm64": ["macos-aarch64-none", "aarch64-apple-darwin"],
  "win32-x64": ["windows-x86_64-none", "x86_64-pc-windows-msvc"], "linux-x64": ["linux-x86_64-gnu", "x86_64-manylinux_2_28"],
  "linux-arm64": ["linux-aarch64-gnu", "aarch64-manylinux_2_28"],
};
// Never used by Wright, and large.
const UNUSED = ["test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "turtle.py"];
const UNUSED_NATIVE = /^(tcl|tk|itcl|thread)\d|^lib(tcl|tk)|^_tkinter/i;

const run = (program, args, options = {}) => execFileSync(program, args, { cwd: root, stdio: ["ignore", "ignore", "inherit"], ...options });
const work = mkdtempSync(join(tmpdir(), "wright-runtime-"));

function python(arch) {
  const [name] = NAMES[`${process.platform}-${arch}`];
  const place = join(work, arch);
  run("uv", ["python", "install", `cpython-${PYTHON}-${name}`, "--install-dir", place, "--no-bin", ...(windows ? ["--no-registry"] : [])]);
  const [found] = readdirSync(place).filter((item) => item.startsWith(`cpython-${PYTHON}`)).sort().reverse();
  return realpathSync(join(place, found));
}

function strip(target) {
  const library = windows ? join(target, "Lib") : join(target, "lib", `python${PYTHON}`);
  for (const name of UNUSED) rmSync(join(library, name), { recursive: true, force: true });
  for (const folder of [join(target, "lib"), join(target, "tcl"), join(target, "DLLs"), join(library, "lib-dynload")]) {
    for (const name of existsSync(folder) ? readdirSync(folder) : []) {
      if (UNUSED_NATIVE.test(name)) rmSync(join(folder, name), { recursive: true, force: true });
    }
  }
  for (const name of ["include", "share"]) rmSync(join(target, name), { recursive: true, force: true });
  return library;
}

function build(arch, wheel, requirements) {
  const [, platform] = NAMES[`${process.platform}-${arch}`];
  const target = join(out, arch, "python");
  rmSync(join(out, arch), { recursive: true, force: true });
  mkdirSync(join(out, arch), { recursive: true });
  cpSync(python(arch), target, { recursive: true, verbatimSymlinks: true });
  const library = strip(target);
  const packages = join(library, "site-packages");
  rmSync(packages, { recursive: true, force: true });
  run("uv", ["pip", "install", "--target", packages, "--python-version", PYTHON, "--python-platform", platform,
    "--only-binary", ":all:", "--no-deps", "--link-mode", "copy", "-r", requirements, wheel]);
  rmSync(join(packages, windows ? "Scripts" : "bin"), { recursive: true, force: true });  // they name the folder of this build
  // Compiled now, and for good: a file written into a signed app later would break its signature.
  run("uv", ["run", "--no-project", "--python", PYTHON, "python", "-m", "compileall", "-q", "-j", "0",
    "--invalidation-mode", "unchecked-hash", library], { env: { ...process.env, PYTHONDONTWRITEBYTECODE: "1" } });
  const program = windows ? "{resources}/python/python.exe" : `{resources}/python/bin/python${PYTHON}`;
  // Isolated: what the terminal sets for other Pythons is not for this one.
  writeFileSync(join(out, arch, "runtime.json"), JSON.stringify({ program, args: ["-I", "-m", "wright.main"] }));
}

const version = /__version__ = "(.+)"/.exec(readFileSync(join(root, "src", "wright", "__init__.py"), "utf8"))[1];
const wanted = process.argv.slice(2);
try {
  run("uv", ["build", "--wheel", "--quiet", "-o", work]);
  const wheel = join(work, readdirSync(work).find((name) => name.endsWith(".whl")));
  const requirements = join(work, "requirements.txt");
  run("uv", ["export", "--quiet", "--frozen", "--no-dev", "--no-emit-project", "--extra", "browser", "-o", requirements]);
  for (const arch of wanted.length ? wanted : [process.arch]) build(arch, wheel, requirements);
  console.log(`Wright ${version} is in ${out}`);
} finally { rmSync(work, { recursive: true, force: true }); }
