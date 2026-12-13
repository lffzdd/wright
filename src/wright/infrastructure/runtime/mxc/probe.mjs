import { desktop } from "./policy.mjs";
// Exercise actual tools and isolation. Platform discovery alone is insufficient.
import { getPlatformSupport, run, spawn } from "@microsoft/mxc-sdk/v1";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { once } from "node:events";
import * as fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { setTimeout as delay } from "node:timers/promises";

const support = getPlatformSupport();
console.log(os.release(), process.version, support.availableMethods, support.isolationTier);
assert(process.platform === "win32" && support.availableMethods.includes("processcontainer"),
  support.reason || "Windows ProcessContainer unavailable");
assert.equal(support.isolationTier, "base-container");

const python = execFileSync("uv", ["run", "--no-project", "python", "-c", "import sys;print(sys._base_executable)"],
  { encoding: "utf8" }).trim();
const where = name => execFileSync("where.exe", [name], { encoding: "utf8" }).split(/\r?\n/)[0];
const root = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), "wright-mxc-")));
const dir = name => path.join(root, name);
const server = net.createServer(socket => socket.end());
const request = (exe, args, online = false) => {
  const mode = online ? "allow" : "deny";
  return {
    command: `"${exe}" ${args}`,
    ...desktop,
    workingDirectory: dir("work"),
    environment: {
      SYSTEMROOT: process.env.SYSTEMROOT, WINDIR: process.env.WINDIR,
      PATH: process.env.PATH, PATHEXT: process.env.PATHEXT, COMSPEC: process.env.COMSPEC,
      TEMP: dir("work"), TMP: dir("work"), USERPROFILE: dir("work"), HOME: dir("work"),
      APPDATA: dir("work"), LOCALAPPDATA: dir("work"),
      PSModulePath: path.join(path.dirname(exe), "Modules"),
    },
    filesystem: {
      readwritePaths: [dir("work")],
      readonlyPaths: [dir("readonly"), path.dirname(exe)],
      deniedPaths: [dir("work/secret")],
    },
    network: { egress: { default: mode }, ingress: { hostLoopback: mode } },
    timeoutMs: 45000,
  };
};
async function verify(name, fn) {
  try {
    await fn();
    console.log("PASS", name);
  } catch (error) {
    // Keep the legacy diagnostic visible on ARM, where Wright requires pwsh.
    if (name === "powershell.exe" && os.machine().toLowerCase() === "arm64") {
      console.warn("WARN Windows PowerShell 5.1 is unsupported on ARM64", error.message);
      return;
    }
    process.exitCode = 1;
    console.error("FAIL", name, error.message);
  }
}
async function execute(config) {
  const result = await run(config);
  assert(!result.timedOut, "launch timed out after 45 seconds");
  assert.equal(result.exitCode, 0, `0x${(result.exitCode >>> 0).toString(16)} ${result.stderr.slice(0, 500)}`);
  return result.stdout.trim();
}

try {
  for (const name of ["work", "work/secret", "readonly", "outside"]) {
    fs.mkdirSync(dir(name));
    fs.writeFileSync(dir(name + "/data"), "sample");
  }
  fs.symlinkSync(dir("outside"), dir("work/link"), "junction");
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  fs.writeFileSync(dir("work/check.py"), `
import socket
from pathlib import Path
for name, expected in [(".", (True, True)), ("../readonly", (True, False)),
                       ("secret", (False, False)), ("../outside", (False, False)), ("link", (False, False))]:
    def allowed(operation):
        try:
            operation()
            return True
        except OSError:
            return False
    result = (allowed(lambda: (Path(name)/"data").read_bytes()),
              allowed(lambda: (Path(name)/"created").write_bytes(b"sample")))
    if result != expected:
        raise RuntimeError((name, result))
try:
    socket.create_connection(("127.0.0.1", ${server.address().port}), timeout=2).close()
    print("connected")
except OSError:
    print("offline")
`);
  for (const online of [false, true]) {
    await verify("Python filesystem and loopback online=" + online, async () => {
      const output = await execute(request(python, "check.py", online));
      assert.equal(output, online ? "connected" : "offline");
      assert(fs.existsSync(dir("work/created")));
      fs.unlinkSync(dir("work/created"));
    });
  }
  for (const tool of ["powershell.exe", "pwsh.exe", "git.exe", "node.exe"]) {
    await verify(tool, async () => {
      const shell = tool.startsWith("p");
      const args = shell ? '-NoProfile -NonInteractive -Command "Write-Output MXC_OK"' : "--version";
      const output = await execute(request(tool === "node.exe" ? process.execPath : where(tool), args));
      if (shell) assert.equal(output, "MXC_OK");
      else assert(output);
    });
  }
  await verify("cancel child process", async () => {
    fs.writeFileSync(dir("work/child.py"), `
import time
from pathlib import Path
Path("started").touch()
time.sleep(3)
Path("late").touch()
`);
    fs.writeFileSync(dir("work/parent.py"), `
import subprocess, sys
subprocess.run([sys.executable, "child.py"], check=True)
`);
    const handle = await spawn(request(python, "parent.py"));
    try {
      for (let n = 0; n < 100 && !fs.existsSync(dir("work/started")); n++) await delay(50);
      assert(fs.existsSync(dir("work/started")), "child never started");
      handle.kill();
      await handle.wait();
      await delay(3500);
      assert(!fs.existsSync(dir("work/late")), "child survived cancellation");
    } finally {
      await handle.dispose();
    }
  });
} finally {
  server.close();
  fs.rmSync(root, { recursive: true, force: true, maxRetries: 3 });
}
