import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import { setLocale } from "../../i18n";
import { BackgroundCommands } from "./BackgroundCommands";

beforeEach(() => setLocale("en"));
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const server = { number: 1, kind: "command" as const, id: "c1", name: "npm run dev", started_at: Date.now() / 1000 - 65, ports: [5173] };

it("shows where a background command serves, and stops it", async () => {
  const stop = vi.spyOn(api, "stopBackground").mockResolvedValue({ stopped: true });
  render(<BackgroundCommands sessionId="s" tasks={[server]} />);
  expect(screen.getByRole("link", { name: "localhost:5173" }).getAttribute("href")).toBe("http://localhost:5173");
  const button = screen.getByRole<HTMLButtonElement>("button", { name: "Stop: npm run dev" });
  fireEvent.click(button);
  expect(stop).toHaveBeenCalledWith("s", "c1");
  await waitFor(() => expect(button.textContent).toBe("Stopping…"));
});

it("can be asked again when the command did not end", async () => {
  vi.spyOn(api, "stopBackground").mockResolvedValue({ stopped: false });
  render(<BackgroundCommands sessionId="s" tasks={[server]} />);
  const button = screen.getByRole<HTMLButtonElement>("button", { name: "Stop: npm run dev" });
  fireEvent.click(button);
  expect(button.disabled).toBe(true);
  await waitFor(() => expect(button.disabled).toBe(false));
});

it("names a command in the agent's words and keeps the command at hand", () => {
  render(<BackgroundCommands sessionId="s" tasks={[{ ...server, name: "Start the site", command: "npm run dev" }]} />);
  expect(screen.getByText("Start the site").getAttribute("title")).toBe("npm run dev");
});
