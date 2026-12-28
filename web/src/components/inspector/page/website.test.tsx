import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { PagePane } from "../PagePane";
import { websiteUrl } from "./website";

afterEach(() => { cleanup(); delete window.wrightDesktop; });

it.each([
  ["example.com", "https://example.com/"], ["example.com/a?b=1", "https://example.com/a?b=1"],
  ["http://example.com", "http://example.com/"], ["192.168.1.5/x", "http://192.168.1.5/x"],
  ["localhost:3000", null], ["5173", null], ["http://127.0.0.1:80", null], ["word", null], ["two words.com", null],
  ["file:///etc/passwd", null], ["javascript:alert(1)", null], ["", null],
])("reads %s as a website or not", (text, url) => { expect(websiteUrl(text)).toBe(url); });

const pane = (url: string, onOpen = vi.fn()) => <PagePane url={url} shown ports={[]} onOpen={onOpen} />;
const type = (text: string) => {
  const input = screen.getByRole("textbox");
  fireEvent.change(input, { target: { value: text } });
  fireEvent.submit(input.closest("form")!);
};

it("takes a website only in the desktop app", () => {
  const onOpen = vi.fn();
  render(pane("", onOpen));
  type("example.com");
  expect(onOpen).not.toHaveBeenCalled();
  expect(screen.getByRole("alert").textContent).toContain("Only pages on this machine");
  cleanup();
  window.wrightDesktop = { platform: "darwin", pickFolder: vi.fn(), onFullScreen: vi.fn() };
  render(pane("", onOpen));
  type("example.com");
  expect(onOpen).toHaveBeenCalledExactlyOnceWith("https://example.com/");
});

it("shows the website apart from Wright, and says when it cannot", () => {
  window.wrightDesktop = { platform: "darwin", pickFolder: vi.fn(), onFullScreen: vi.fn() };
  const onOpen = vi.fn();
  const { container } = render(pane("https://example.com/", onOpen));
  const view = container.querySelector("webview")!;
  expect(view.getAttribute("partition")).toBe("persist:browser");
  fireEvent(view, Object.assign(new Event("did-fail-load"), { errorCode: -3, isMainFrame: true }));
  expect(screen.queryByRole("alert")).toBeNull();
  fireEvent(view, Object.assign(new Event("did-fail-load"), { errorCode: -105, errorDescription: "ERR_NAME", isMainFrame: true }));
  expect(screen.getByRole("alert").textContent).toContain("ERR_NAME");
  type("localhost:3000");
  expect(onOpen).toHaveBeenCalledExactlyOnceWith("http://localhost:3000/");
});
