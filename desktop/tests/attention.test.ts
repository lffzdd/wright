import { mkdtempSync, writeFileSync } from "node:fs";
import { createServer, type IncomingMessage } from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, it } from "vitest";
import { Attention, waiting, wouldStop } from "../src/attention.js";
import { Client, type Look, type RunningSession } from "../src/client.js";
import { Store } from "../src/store.js";

const session = (state: RunningSession["state"], own = true): RunningSession => (
  { session_id: state, title: state, project_root: "/p", own, state });

it("counts what waits, and what would stop with the app", () => {
  const sessions = [session("working"), session("waiting", false), session("idle"), session("queued")];
  expect(waiting(sessions)).toBe(1);
  expect(wouldStop(sessions).map((item) => item.state)).toEqual(["working", "queued"]);
});

it("tells what happened, and notices when nobody answers any more", async () => {
  const answers: (() => Promise<Look>)[] = [
    () => Promise.resolve({ sessions: [session("waiting")], notices: [{ title: "t", body: "b", session: "s" }], language: "en" }),
    () => Promise.reject(new Error("gone")),
  ];
  const attention = new Attention(5);
  const seen: string[] = [];
  attention.on("notice", (notice) => seen.push(notice.session));
  const silent = new Promise<void>((resolve) => { attention.on("silent", resolve); });
  attention.follow({ look: () => (answers.length > 1 ? answers.shift()! : answers[0])() } as unknown as Client);
  await silent;
  expect(seen).toEqual(["s"]);
});

it("signs in once and sends what the console asks for", async () => {
  const requests: IncomingMessage[] = [];
  const server = createServer((request, response) => {
    requests.push(request);
    if (request.url?.endsWith("/exchange")) response.setHeader("Set-Cookie", "wright=one; HttpOnly; Path=/");
    if (request.url?.endsWith("/workspaces")) response.statusCode = 400;
    response.end(JSON.stringify(response.statusCode === 400 ? { detail: { message: "not a folder" } } : { sessions: [] }));
  }).listen(0, "127.0.0.1");
  await new Promise((resolve) => { server.once("listening", resolve); });
  const origin = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  const client = new Client(`${origin}/#bootstrap=abc`);
  await client.look();
  await client.look();
  await expect(client.openFolder("/x")).rejects.toThrow("not a folder");
  expect(requests.map((item) => item.url)).toEqual(
    ["/api/v1/auth/exchange", "/api/v1/desktop/look", "/api/v1/desktop/look", "/api/v1/workspaces"]);
  expect(requests[1].headers).toMatchObject({ cookie: "wright=one", origin });
  server.close();
});

it("starts over from a broken file", () => {
  const path = join(mkdtempSync(join(tmpdir(), "wright-store-")), "desktop.json");
  writeFileSync(path, "{broken");
  const store = new Store(path);
  expect(store.get("port")).toBeUndefined();
  store.set({ port: 4000 });
  store.set({ language: "en" });
  expect([new Store(path).get("port"), new Store(path).get("language")]).toEqual([4000, "en"]);
});
