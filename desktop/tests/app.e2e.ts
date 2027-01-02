/**
 * The real app with the real Wright and a scripted model. Needs a built `dist/` and the `.venv` of the checkout.
 * `WRIGHT_DESKTOP_APP` names the program of a packaged app to try instead.
 */
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { _electron, type ElectronApplication, type Page } from "playwright";
import { afterAll, afterEach, beforeAll, expect, it } from "vitest";
import { anyPort } from "../src/backend.js";

const PACKAGED = process.env.WRIGHT_DESKTOP_APP;
const SHOTS = process.env.WRIGHT_DESKTOP_SHOTS;
const checkout = join(import.meta.dirname, "..", "..");
const python = join(checkout, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const root = realpathSync(mkdtempSync(join(tmpdir(), "wd-")));
const workspace = join(root, "shop");
const home = join(root, "home");
const env = {
  ...process.env as Record<string, string>, WRIGHT_HOME: home, WRIGHT_KEY_STORAGE: "file", FAKE_API_KEY: "sk-e2e",
  OPENAI_MODEL: "fake-model", WRIGHT_DESKTOP_DATA: join(root, "data"), WRIGHT_INTERFACE_LANGUAGE: "en",
};
let model: ChildProcess;
let app: ElectronApplication | null = null;

const script = (...replies: object[]) => writeFileSync(join(root, "queue.json"), JSON.stringify(replies));
const wright = (...args: string[]) => execFileSync(python, ["-m", "wright.main", ...args], { env, cwd: root, encoding: "utf8" });

function launch(args: string[], more: Record<string, string> = {}): Promise<ElectronApplication> {
  // The machines that test have no helper for the sandbox of an app that is not installed.
  const all = [...args, ...(process.platform === "linux" ? ["--no-sandbox"] : []), ...(PACKAGED ? [] : [join(checkout, "desktop")])];
  return _electron.launch({ args: all, env: { ...env, ...more }, executablePath: PACKAGED });
}

async function open(...args: string[]): Promise<Page> {
  app = await launch(args);
  app.process().stderr?.on("data", (said: Buffer) => { if (/Error/.test(String(said))) console.log(String(said)); });
  const page = await app.firstWindow();
  await page.waitForSelector(".composer [role=textbox]", { timeout: 60_000 });
  // On a cold start the page is ready before its window shows, and until then keys go nowhere.
  await expect.poll(() => app!.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].isVisible())).toBe(true);
  return page;
}

async function send(page: Page, words: string): Promise<void> {
  await page.locator(".composer [role=textbox]").first().fill(words);
  await page.keyboard.press("Enter");
}

async function shot(page: Page, name: string): Promise<void> {
  if (SHOTS) await page.screenshot({ path: join(SHOTS, `${name}.png`) });
}

/** Answers the question at the end the way a person would, and waits until the app is gone. */
async function quit(button: string): Promise<string> {
  const running = app!;
  let gone = false;
  running.process().once("exit", () => { gone = true; });
  const asked = await running.evaluate(({ app: electron, dialog }, chosen) => new Promise<string>((resolve) => {
    dialog.showMessageBox = ((options: Electron.MessageBoxOptions) => {
      resolve(options.message);
      return Promise.resolve({ response: options.buttons!.indexOf(chosen), checkboxChecked: false });
    }) as typeof dialog.showMessageBox;
    electron.once("will-quit", () => resolve(""));
    electron.quit();
  }), button).catch(() => "");
  if (button !== "Cancel") {
    // Not its "close": Wright, when it goes on, may still hold the output of the app.
    await expect.poll(() => gone, { timeout: 20_000 }).toBe(true);
    app = null;
  }
  return asked;
}

beforeAll(async () => {
  mkdirSync(workspace);
  mkdirSync(join(home, "cache", "models"), { recursive: true });
  writeFileSync(join(workspace, "a.txt"), "one\n");
  execFileSync("git", ["init", "-q"], { cwd: workspace });
  script();
  const port = await anyPort();
  model = spawn(python, [join(checkout, "tests", "e2e_web", "fake_llm.py"), String(port)], {
    env: { ...env, FAKE_LLM_QUEUE: join(root, "queue.json"), FAKE_LLM_LOG: join(root, "requests.jsonl") }, stdio: "ignore",
  });
  writeFileSync(join(home, "permission_settings.json"), JSON.stringify({ version: 2, mode: "default" }));
  writeFileSync(join(home, "providers.json"), JSON.stringify(
    { providers: { fake: { name: "Fake", base_url: `http://127.0.0.1:${port}/v1` } } }));
  writeFileSync(join(home, "cache", "models", "fake.json"), JSON.stringify(
    { models: ["fake-model"], fetched_at: Date.now() / 1000, error: "" }));
  if (PACKAGED) {
    execFileSync(python, ["-c", "import sys; from pathlib import Path; "
      + "from wright.application.workspace.catalog import WorkspaceCatalog; WorkspaceCatalog().open(Path(sys.argv[1]))", workspace], { env });
  }
});

afterEach(async ({ task }) => {
  if (task.result?.state === "fail") {
    const page = app?.windows()[0];
    if (page) await shot(page, `failed-${task.name.slice(0, 12).replace(/\W/g, "-")}`).catch(() => undefined);
  }
  await app?.close().catch(() => undefined); app = null;
});
afterAll(() => {
  if (process.platform !== "win32") try { wright("background", "stop"); } catch { /* nothing runs */ }
  model.kill();
  try { rmSync(root, { recursive: true, force: true, maxRetries: 5 }); } catch { /* Windows holds what just ended */ }
});

// A packaged app loads nothing into itself from outside, so there the question could not be answered.
it.skipIf(PACKAGED)("asks for a folder the first time, and shows its project", async () => {
  // The question comes before anything can be replaced from here, so the answer is given by a file read at the start.
  app = await launch(["-r", join(import.meta.dirname, "pick-folder.cjs")], { PICK_FOLDER: workspace });
  const page = await app.firstWindow();
  await page.waitForSelector(".composer [role=textbox]", { timeout: 60_000 });
  await expect.poll(() => page.locator(".sidebar").innerText()).toContain("shop");
  expect(await page.evaluate(() => ({ node: typeof (globalThis as { require?: unknown }).require, app: Object.keys(window.wrightDesktop!) })))
    .toEqual({ node: "undefined", app: ["platform", "pickFolder", "update", "retry", "onFullScreen"] });
  const other = join(root, "other");
  mkdirSync(other);
  await app.evaluate(({ app: electron }, path) => { electron.emit("open-file", { preventDefault: () => undefined }, path); }, other);
  await expect.poll(() => page.locator(".sidebar").innerText()).toContain("other");
  await app.evaluate(({ app: electron }, path) => { electron.emit("open-file", { preventDefault: () => undefined }, path); }, workspace);
  await expect.poll(() => page.locator(".sidebar").innerText()).toContain("shop");
  await shot(page, "first");
});

it.skipIf(process.platform === "win32")("goes on without the app, and is found again", async () => {
  const page = await open();
  script({ content: "Begun.", hold: "go" });
  await send(page, "a long question");
  await page.getByText("Begun.").first().waitFor();
  await expect.poll(() => app!.evaluate(({ Menu }) => Menu.getApplicationMenu()!.items.length)).toBeGreaterThan(3);
  expect(await quit("Cancel")).toContain("1 session");
  expect(await page.getByText("Begun.").first().isVisible()).toBe(true);
  await quit("Keep Working");
  expect(JSON.parse(wright("background", "list", "--json"))).toMatchObject([{ state: "working", background: true }]);

  const again = await open();
  await again.getByText("Begun.").first().waitFor();
  writeFileSync(join(root, "go"), "");
  await expect.poll(() => JSON.parse(wright("background", "list", "--json")).filter(
    (item: { state: string }) => item.state === "working"), { timeout: 20_000 }).toEqual([]);
  // That console is not ours: it stays when the app goes, and nothing is asked.
  expect(await quit("")).toBe("");
  wright("background", "stop");
});

it("tells of a question while the window is away, and leads to it", async () => {
  const page = await open();
  await app!.evaluate(({ BrowserWindow, Notification }) => {
    const said: { title: string; body: string }[] = [];
    Object.assign(globalThis, { said });
    Notification.isSupported = () => true;  // a machine that only tests has nothing to show them with
    Notification.prototype.show = function show(this: Electron.Notification) {
      said.push({ title: this.title, body: this.body });
      Object.assign(globalThis, { last: this });
    };
    BrowserWindow.prototype.isFocused = () => false;
  });
  script({ tool_calls: [{ id: "w1", name: "write", arguments: JSON.stringify({ file: "made.txt", content: "new\n" }) }] },
    { content: "Written.", finish_reason: "stop" });
  await page.keyboard.press("Alt+n");
  await send(page, "write a file");
  await page.locator(".approval-card").waitFor();
  await app!.evaluate(({ BrowserWindow }) => {
    const [shown] = BrowserWindow.getAllWindows();
    if (process.platform === "linux") shown.hide();  // where closing it means to quit
    else shown.close();
  });
  const said = () => app!.evaluate(() => (globalThis as unknown as { said: { title: string; body: string }[] }).said);
  await expect.poll(said, { timeout: 20_000 }).toEqual([{ title: "write a file", body: "Needs your answer" }]);
  if (process.platform === "darwin") {
    expect(await app!.evaluate(({ app: electron }) => electron.dock!.getBadge())).toBe("1");
  }
  expect(await app!.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].isVisible())).toBe(false);
  await app!.evaluate(() => { (globalThis as unknown as { last: Electron.Notification }).last.emit("click"); });
  await expect.poll(() => app!.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].isVisible())).toBe(true);
  await shot(page, "waiting");
  // This copy cannot replace itself, so the person is shown where the new version is.
  await app!.evaluate(({ shell }) => {
    shell.openExternal = (url) => { Object.assign(globalThis, { opened: url }); return Promise.resolve(); };
  });
  const releases = "https://github.com/lffzdd/wright/releases/tag/v9.0.0";
  expect(await page.evaluate((url) => (window.wrightDesktop!.update as (page: string) => Promise<string>)(url), releases)).toBe("page");
  expect(await app!.evaluate(() => (globalThis as unknown as { opened: string }).opened)).toBe(releases);
  await page.locator(".approval-card button.primary").click();
  await page.getByText("Written.").first().waitFor();
  expect(existsSync(join(workspace, "made.txt"))).toBe(true);
  await quit("Stop and Quit");
});

it("shows a website in the panel, apart from Wright", async () => {
  const seen: { path: string; agent: string; cookie: string }[] = [];
  const site = createServer((request, response) => {
    seen.push({ path: request.url!, agent: String(request.headers["user-agent"]), cookie: String(request.headers.cookie ?? "") });
    response.setHeader("Set-Cookie", "signed=in");
    response.setHeader("X-Frame-Options", "DENY");
    response.setHeader("Content-Type", "text/html");
    response.end(`<title>Shop ${request.url}</title><h1>The website</h1>
      <a id="next" href="/next">next</a> <a id="tab" href="/tab" target="_blank">tab</a>`);
  }).listen(0, "127.0.0.1");
  await new Promise((resolve) => { site.once("listening", resolve); });
  const { port } = site.address() as AddressInfo;
  const page = await open("--no-proxy-server", `--host-resolver-rules=MAP site.example 127.0.0.1:${port}`);
  await page.getByText("Written.").first().waitFor();
  const add = page.getByRole("button", { name: "Open in a tab" });
  // A small screen has the panel folded, and it may be about to open by itself.
  await expect.poll(async () => {
    if (!await add.isVisible()) await page.locator("[aria-controls=workspace-inspector]").click();
    return add.isVisible();
  }, { interval: 1000, timeout: 20_000 }).toBe(true);
  await add.click();
  await page.getByRole("menuitem", { name: "Page" }).click();
  const address = page.locator(".page-bar input");
  await address.fill("not an address");
  await address.press("Enter");
  await page.getByText("Enter an address").waitFor();
  await address.fill("http://site.example/");
  await address.press("Enter");
  const guest = () => app!.evaluate(({ webContents }) => webContents.getAllWebContents()
    .filter((item) => item.getType() === "webview").map((item) => item.getURL()));
  await expect.poll(guest).toEqual(["http://site.example/"]);
  await page.getByRole("tab", { name: "Shop /" }).waitFor();
  const run = (script: string) => app!.evaluate(({ webContents }, code) => webContents.getAllWebContents()
    .find((item) => item.getType() === "webview")!.executeJavaScript(code, true) as Promise<unknown>, script);
  expect(await run("[typeof require, typeof process, typeof wrightDesktop, document.querySelector('h1').offsetHeight > 0]"))
    .toEqual(["undefined", "undefined", "undefined", true]);
  expect(await run("Notification.requestPermission()")).toBe("denied");
  await run("document.querySelector('#next').click()");
  await page.getByRole("tab", { name: "Shop /next" }).waitFor();
  await run("document.querySelector('#tab').click()");
  await page.getByRole("tab", { name: "Shop /tab" }).waitFor();
  await page.getByRole("button", { name: "Back" }).click();
  await expect.poll(guest).toEqual(["http://site.example/next"]);
  await shot(page, "website");
  expect(seen[0].agent).not.toMatch(/Electron|wright/i);
  expect(seen[0].cookie).toBe("");
  expect(seen.at(-1)!.cookie).toBe("signed=in");
  expect(await app!.evaluate(({ session }) => session.defaultSession.cookies.get({ url: "http://site.example/" }))).toEqual([]);
  site.close();
});

it.skipIf(process.platform === "win32")("comes back when Wright crashes, with what was typed still there", async () => {
  const page = await open();
  await page.locator(".sidebar").getByText("write a file").waitFor({ state: "attached" });  // loaded: before that a crash loads it anew
  await page.locator(".composer [role=textbox]").first().fill("not sent yet");
  const live = JSON.parse(execFileSync(python, ["-c",
    "import json,subprocess,sys; print(json.dumps([int(l.split()[0]) for l in subprocess.run(['ps','-axo','pid=,command='],"
    + "capture_output=True,text=True).stdout.splitlines() if '--desktop' in l and sys.argv[1] in l and 'subprocess' not in l]))",
    String(new URL(page.url()).port)], { encoding: "utf8" })) as number[];
  expect(live.length).toBeGreaterThan(0);
  const before = new URL(page.url()).port;
  for (const pid of live) process.kill(pid, "SIGKILL");
  await page.waitForTimeout(6_000);
  await page.locator(".rail-toggle").first().waitFor();
  expect(new URL(page.url()).port).toBe(before);
  expect(await page.locator(".composer [role=textbox]").first().innerText()).toBe("not sent yet");
  const answer = await page.evaluate(() => fetch("/api/v1/project").then((found) => found.status));
  expect(answer).toBe(200);
  expect(readdirSync(join(root, "data"))).toContain("desktop.json");
}, 60_000);
