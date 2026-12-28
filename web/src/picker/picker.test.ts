import { afterEach, describe as group, expect, it, vi } from "vitest";
import { originOf, selectorOf } from "./describe";
import { readMessage } from "./protocol";
import { relayFor, relayRequests } from "./relay";

afterEach(() => { document.body.innerHTML = ""; vi.unstubAllGlobals(); });

const find = (selector: string) => document.querySelector(selector) as Element & Record<string, unknown>;

group("where an element is", () => {
  it("is found again by its path, from the nearest id that is the only one", () => {
    // jsdom has none.
    vi.stubGlobal("CSS", { escape: (text: string) => text });
    document.body.innerHTML = `<main id="a"><p></p><ul id="b"><li><i></i></li><li><i class="x"></i></li></ul></main>
      <p id="twice"><b></b></p><p id="twice"></p>`;
    expect(selectorOf(find(".x"))).toBe("#b > li:nth-of-type(2) > i");
    const inside = find("#twice b");
    expect(document.querySelector(selectorOf(inside))).toBe(inside);
    expect(selectorOf(inside)).toBe("body > p:nth-of-type(1) > b");
  });

  it("is told by the framework of the page", () => {
    document.body.innerHTML = "<i id=r></i><i id=o></i><i id=v></i><i id=s></i><b><u id=n></u></b>";
    const App = () => null;
    const Card = Object.assign(() => null, { displayName: "Card" });
    const stack = [
      "Error: react-stack-top-frame", "    at exports.jsxDEV (http://localhost:1/node_modules/.vite/deps/react.js?v=1:2:3)",
      "    at Card (http://localhost:1/src/ui/Card.tsx?t=17:9:3)",
    ].join("\n");
    const fiber = { type: "i", _debugStack: { stack }, return: { type: Card, return: { type: App, return: null } } };
    find("#r").__reactFiber$x = fiber;
    expect(originOf(find("#r"))).toEqual({ components: ["Card", "App"], source: "src/ui/Card.tsx" });
    find("#o").__reactFiber$x = { ...fiber, _debugSource: { fileName: "/p/src/Card.jsx", lineNumber: 4 } };
    expect(originOf(find("#o")).source).toBe("/p/src/Card.jsx:4");
    find("#v").__vueParentComponent = { type: { __file: "/p/src/Bar.vue" }, parent: { type: { name: "Root" } } };
    expect(originOf(find("#v"))).toEqual({ components: ["Bar", "Root"], source: "/p/src/Bar.vue" });
    find("#s").__svelte_meta = { loc: { file: "src/A.svelte", line: 7 } };
    expect(originOf(find("#s")).source).toBe("src/A.svelte:7");
    expect(originOf(find("#n"))).toEqual({ components: [], source: "" });
  });
});

const box = { x: 1, y: 2, width: 3, height: 4 };

it("takes nothing from a page that is not in the shape it must have", () => {
  for (const data of [null, "ready", {}, { wright: "send" }, { wright: "moved", box: { ...box, x: "1" } },
    { wright: "picked", box }, { wright: "key", key: "Enter" }]) expect(readMessage(data)).toBeNull();
  const element = { tag: "i", selector: "i", box, text: "x".repeat(999), classes: [1, "a"], onclick: "bad" };
  const picked = { elements: [element, { tag: "b" }], page: "http://localhost:1", path: "javascript:1", view: null };
  const read = readMessage({ wright: "picked", box, picked });
  if (read?.wright !== "picked") throw new Error("not read");
  expect(read.picked).toMatchObject({ path: "/", view: { width: 0, height: 0 } });
  expect(read.picked.elements).toHaveLength(1);
  expect(read.picked.elements[0].text).toHaveLength(200);
  expect(read.picked.elements[0].classes).toEqual(["a"]);
  expect(read.picked.elements[0]).not.toHaveProperty("onclick");
});

group("what the page asks of other servers", () => {
  const here = new URL("http://127.0.0.1:41000/");
  const relay = relayFor("http://localhost:3000", here);

  it("goes by the console's proxy only where the page's address matters", () => {
    expect(relay("http://localhost:4000/a?b=1", false)).toBe("/__wright/without/http/localhost:4000/a?b=1");
    expect(relay("ws://localhost:4000/live", true)).toBe("/__wright/with/http/localhost:4000/live");
    expect(relay("http://localhost:3000/own", false)).toBe("/own");
    for (const url of ["http://127.0.0.1:41000/x", "https://example.com/", "data:,a"]) expect(relay(url, false)).toBeNull();
  });

  it("sends a request's own cookies choice and headers along", async () => {
    const plain = vi.fn(async () => new Response("ok"));
    const calls: string[] = [];
    class Old {
      withCredentials = false;
      open(method: string, url: string) { calls.push(`${method} ${url}`); }
      setRequestHeader(name: string, value: string) { calls.push(`${name}=${value}`); }
      send() { calls.push("send"); }
    }
    vi.stubGlobal("fetch", plain);
    vi.stubGlobal("XMLHttpRequest", Old);
    vi.stubGlobal("WebSocket", class {});
    vi.stubGlobal("EventSource", class {});
    relayRequests(relay);
    await fetch("http://localhost:4000/a", { credentials: "include", method: "POST" });
    expect(plain).toHaveBeenLastCalledWith("/__wright/with/http/localhost:4000/a",
      { method: "POST", mode: "same-origin", credentials: "same-origin" });
    await fetch("https://example.com/", { method: "POST" });
    expect(plain).toHaveBeenLastCalledWith("https://example.com/", { method: "POST" });
    const request = new XMLHttpRequest();
    request.open("GET", "http://localhost:4000/b");
    request.setRequestHeader("X-A", "1");
    // As axios does: after the address and the headers.
    request.withCredentials = true;
    request.send();
    expect(calls).toEqual(["GET /__wright/without/http/localhost:4000/b", "X-A=1",
      "GET /__wright/with/http/localhost:4000/b", "X-A=1", "send"]);
  });
});
