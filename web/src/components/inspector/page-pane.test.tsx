import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import { localPageUrl, useLocalPageLinks } from "./localPage";
import { PagePane } from "./PagePane";

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.useRealTimers(); });

it.each([
  ["5173", "http://localhost:5173/"], [":5173/a?b=1#c", "http://localhost:5173/a?b=1#c"],
  ["localhost:3000/login", "http://localhost:3000/login"], ["http://0.0.0.0:8000", "http://localhost:8000/"],
  ["http://[::1]:8000/", "http://localhost:8000/"], ["https://127.0.0.1:8443/x", "https://127.0.0.1:8443/x"],
  ["example.com", null], ["https://localhost.example.com", null], ["http://localhost@example.com", null],
  ["file:///etc/passwd", null], ["javascript:alert(1)", null], ["", null],
])("reads %s as a page of this machine or not", (text, url) => { expect(localPageUrl(text)).toBe(url); });

function Links({ open }: { open: (url: string) => void }) {
  useLocalPageLinks(open);
  return <>
    <a href="http://localhost:5173/a" target="_blank" rel="noreferrer">page</a>
    <a href="https://example.com/" target="_blank" rel="noreferrer">site</a>
    <a href="http://localhost:5173/a" target="_blank" rel="noreferrer" data-outside>outside</a>
  </>;
}

it("takes a plain click on a local link into the panel and leaves every other to the browser", () => {
  const open = vi.fn();
  render(<Links open={open} />);
  expect(fireEvent.click(screen.getByText("page"))).toBe(false);
  expect(open).toHaveBeenCalledExactlyOnceWith("http://localhost:5173/a");
  // jsdom cannot open a page; what matters is that the click was not taken.
  const stop = (event: Event) => { taken.push(event.defaultPrevented); event.preventDefault(); };
  const taken: boolean[] = [];
  window.addEventListener("click", stop);
  fireEvent.click(screen.getByText("page"), { metaKey: true });
  fireEvent.click(screen.getByText("site"));
  fireEvent.click(screen.getByText("outside"));
  window.removeEventListener("click", stop);
  expect(taken).toEqual([false, false, false]);
  expect(open).toHaveBeenCalledTimes(1);
});

const pane = (url: string, onOpen = vi.fn()) => <PagePane url={url} shown ports={[5173]} onOpen={onOpen} />;

it("shows the page once its server answers", async () => {
  vi.useFakeTimers();
  const ask = vi.spyOn(api, "localPage").mockResolvedValue({ state: "unreachable" });
  const { container } = render(pane("http://localhost:5173/"));
  await act(async () => { await vi.advanceTimersByTimeAsync(0); });
  expect(screen.getByText(/Nothing answers at localhost:5173 yet/)).toBeTruthy();
  expect(container.querySelector("iframe")).toBeNull();
  ask.mockResolvedValue({ state: "ok" });
  await act(async () => { await vi.advanceTimersByTimeAsync(1600); });
  const frame = container.querySelector("iframe")!;
  expect(frame.src).toBe("http://localhost:5173/");
  // The page must not be able to take the console's place.
  expect(frame.getAttribute("sandbox")).not.toContain("top-navigation");
  const asked = ask.mock.calls.length;
  await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
  expect(ask).toHaveBeenCalledTimes(asked);
  fireEvent.click(screen.getByRole("button", { name: "Reload the page" }));
  await act(async () => { await vi.advanceTimersByTimeAsync(0); });
  expect(container.querySelector("iframe")).not.toBe(frame);
});

it("says when a page leads off this machine, and offers the browser", async () => {
  vi.spyOn(api, "localPage").mockResolvedValue({ state: "refused" });
  render(pane("http://localhost:5173/"));
  expect(await screen.findByText(/leads to a page that is not on this machine/)).toBeTruthy();
  expect(screen.getAllByRole("link", { name: "Open in the browser" })).toHaveLength(2);
});

it("asks for an address, offers the ports in use and refuses other sites", () => {
  const onOpen = vi.fn();
  render(pane("", onOpen));
  fireEvent.click(screen.getByRole("button", { name: "localhost:5173" }));
  expect(onOpen).toHaveBeenLastCalledWith("http://localhost:5173/");
  const field = screen.getByRole("textbox", { name: "Address on this machine" });
  fireEvent.change(field, { target: { value: "example.com" } });
  fireEvent.submit(field);
  expect(screen.getByRole("alert").textContent).toContain("Only pages on this machine");
  expect(onOpen).toHaveBeenCalledTimes(1);
  fireEvent.change(field, { target: { value: "3000/login" } });
  fireEvent.submit(field);
  expect(onOpen).toHaveBeenLastCalledWith("http://localhost:3000/login");
});
