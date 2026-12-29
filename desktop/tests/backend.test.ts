import { chmodSync, existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { anyPort, Backend, portFree, type StartError } from "../src/backend.js";
import { readEnvironment, terminalEnvironment } from "../src/environment.js";

const URL_LINE = "Wright Web: http://127.0.0.1:4000/#bootstrap=abc";
const made: Backend[] = [];

/** A stand-in for `wright`, as a small Node program. */
function backend(source: string, times: { startMs?: number; endMs?: number } = {}) {
  const folder = mkdtempSync(join(tmpdir(), "wright-desktop-"));
  const program = join(folder, "wright.mjs");
  const notes = join(folder, "notes");
  writeFileSync(program, `import { appendFileSync, existsSync } from "node:fs";
    const note = (text) => appendFileSync(${JSON.stringify(notes)}, text + "\\n");
    const noted = existsSync(${JSON.stringify(notes)});
    ${source}`);
  const made_ = new Backend({
    command: () => ({ program: process.execPath, args: [program] }), environment: () => Promise.resolve({ ...process.env }),
    port: () => Promise.resolve(4000), cwd: folder, ...times,
  });
  made.push(made_);
  return { backend: made_, notes: () => (existsSync(notes) ? readFileSync(notes, "utf8").trim().split("\n") : []) };
}

const SERVES = `console.log(${JSON.stringify(URL_LINE)});
  process.stdin.on("data", (data) => note("said " + data.toString().trim()));
  process.stdin.on("end", () => { note("end"); process.exit(0); });`;

afterEach(async () => { await Promise.all(made.splice(0).map((item) => item.end())); });

describe("the console behind the window", () => {
  it("tells its address, and ends in order with the app", async () => {
    const { backend: wright, notes } = backend(`note(process.argv.slice(2).join(" ")); ${SERVES}`);
    expect(await wright.start("/some/project")).toEqual({ kind: "ready", url: "http://127.0.0.1:4000/#bootstrap=abc" });
    expect(wright.owned).toBe(true);
    await wright.end();
    expect(notes()).toEqual(["--ui web --no-open --desktop --web-port 4000 --workspace /some/project", "end"]);
  });

  it("is told when the work goes on without the app", async () => {
    const { backend: wright, notes } = backend(SERVES);
    await wright.start();
    await wright.leave();
    await expect.poll(notes).toEqual(["said leave", "end"]);
  });

  it("knows a console that already runs from its own", async () => {
    const { backend: wright } = backend(`console.log(${JSON.stringify(URL_LINE)});`);
    expect((await wright.start()).kind).toBe("ready");
    await expect.poll(() => wright.owned).toBe(false);
  });

  it("says when a folder has to be chosen, and why a start failed", async () => {
    expect(await backend("process.exit(3)").backend.start()).toEqual({ kind: "no-project" });
    const failed = await backend(`console.error("the settings are broken"); process.exit(1);`).backend.start()
      .catch((error: StartError) => error) as StartError;
    expect(failed.output).toContain("the settings are broken");
    const late = await backend("setInterval(() => {}, 1000);", { startMs: 300 }).backend.start()
      .catch((error: StartError) => error) as StartError;
    expect(late.message).toBe("timeout");
  });

  it("comes back after a crash", async () => {
    const { backend: wright, notes } = backend(`note("start"); if (!noted) setTimeout(() => process.exit(7), 200); ${SERVES}`);
    const again = new Promise((resolve) => { wright.once("ready", resolve); });
    await wright.start();
    expect(await again).toBe("http://127.0.0.1:4000/#bootstrap=abc");
    expect(notes()).toEqual(["start", "start"]);
  });

  it("does not wait for ever for one that hangs", async () => {
    const { backend: wright } = backend(`console.log(${JSON.stringify(URL_LINE)}); setInterval(() => {}, 1000);`, { endMs: 200 });
    await wright.start();
    await wright.end();
  });
});

describe("the environment of the terminal", () => {
  it("is found between the marks, whatever the shell says around it", () => {
    const mark = "__WRIGHT_ENVIRONMENT__";
    expect(readEnvironment(`Welcome!\n${mark}PATH=/a:/b\0MORE=x=y\nz\0${mark}bye`)).toEqual({ PATH: "/a:/b", MORE: "x=y\nz" });
    expect(readEnvironment("nothing")).toBeNull();
  });

  it.skipIf(process.platform === "win32")("comes from the shell, or from the app when the shell fails", async () => {
    const shell = join(mkdtempSync(join(tmpdir(), "wright-shell-")), "shell");
    writeFileSync(shell, `#!/bin/sh\necho hello\nexport FROM_SHELL=yes\neval "$2"\n`);
    chmodSync(shell, 0o755);
    expect((await terminalEnvironment(shell)).FROM_SHELL).toBe("yes");
    expect((await terminalEnvironment("/nowhere/shell")).PATH).toBe(process.env.PATH);
  });
});

it("finds a port that is free", async () => {
  const port = await anyPort();
  expect(await portFree(port)).toBe(true);
  const server = createServer().listen(port, "127.0.0.1");
  await new Promise((resolve) => { server.once("listening", resolve); });
  expect(await portFree(port)).toBe(false);
  server.close();
});
