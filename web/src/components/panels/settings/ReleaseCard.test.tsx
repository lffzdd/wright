import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { setLocale } from "../../../i18n";
import { UpdatePill } from "../../session/UpdatePill";
import { ReleaseCard } from "./ReleaseCard";

const fetcher = vi.fn();
const reply = (body: unknown, status = 200) => Promise.resolve(
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } }),
);
const RELEASE = { current: "0.1.0", latest: "0.2.0", available: true, url: null, notes: "- Faster", previous: "0.0.9" };

beforeEach(() => { setLocale("en"); fetcher.mockReset(); vi.stubGlobal("fetch", fetcher); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it("shows what changed, installs it and asks for a restart", async () => {
  fetcher.mockImplementation((_url: string, init?: RequestInit) => reply(init?.method === "POST" ? { version: "0.2.0" } : RELEASE));
  render(<ReleaseCard />);
  fireEvent.click(screen.getByRole("button", { name: "Check for updates" }));
  await screen.findByText("Faster");
  expect(screen.getByRole("button", { name: "Go back to 0.0.9" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Update" }));
  await screen.findByText(/Version 0.2.0 is installed. Restart Wright/);
  expect(fetcher.mock.calls.at(-1)?.[0]).toBe("/api/v1/settings/release/install");
});

it("keeps the choice when the installation fails", async () => {
  fetcher.mockImplementation((_url: string, init?: RequestInit) => (
    init?.method === "POST" ? reply({ detail: "no network" }, 409) : reply(RELEASE)
  ));
  render(<ReleaseCard />);
  fireEvent.click(screen.getByRole("button", { name: "Check for updates" }));
  fireEvent.click(await screen.findByRole("button", { name: "Update" }));
  expect((await screen.findByRole("alert")).textContent).toContain("no network");
  expect(screen.getByRole("button", { name: "Update" })).toBeTruthy();
});

it("offers a newer version at the foot of the sidebar, and nothing otherwise", async () => {
  fetcher.mockImplementation(() => reply({ version: "0.2.0" }));
  const open = vi.fn();
  const view = render(<UpdatePill enabled open={open} />);
  fireEvent.click(await screen.findByRole("button", { name: "Update" }));
  expect(open).toHaveBeenCalledOnce();
  view.unmount();
  fetcher.mockImplementation(() => reply({ version: "" }));
  render(<UpdatePill enabled open={open} />);
  await Promise.resolve();
  expect(screen.queryByRole("button")).toBeNull();
});

it("leaves the update to the desktop app, and says when its page was opened instead", async () => {
  const update = vi.fn().mockResolvedValue("page");
  window.wrightDesktop = { platform: "darwin", pickFolder: vi.fn(), update, onFullScreen: vi.fn() };
  fetcher.mockImplementation(() => reply({ ...RELEASE, url: "https://github.com/x", previous: "", in_app: true }));
  render(<ReleaseCard />);
  fireEvent.click(screen.getByRole("button", { name: "Check for updates" }));
  fireEvent.click(await screen.findByRole("button", { name: "Update" }));
  await screen.findByText(/Download it there and replace the app/);
  expect(update).toHaveBeenCalledWith("https://github.com/x");
  expect(fetcher).toHaveBeenCalledOnce();
  delete window.wrightDesktop;
});
