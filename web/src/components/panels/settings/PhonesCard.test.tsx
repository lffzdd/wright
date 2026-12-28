import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../../api";
import type { RemoteView } from "../../../types";
import { DialogHost } from "../../ui/dialogs";
import { PhonesCard } from "./PhonesCard";
import type { Run } from "./useRuntimeSettings";

const OFF: RemoteView = { enabled: false, relay: "", has_password: false, state: "off", problem: "", devices: [] };
const ON: RemoteView = { ...OFF, enabled: true, relay: "https://relay.example.com", state: "connected" };
const PHONE = { id: "p1", name: "iPhone · Safari", paired_at: 1, seen_at: 1, notifications: true };
const run: Run = (work) => work();

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

function show(view: RemoteView) {
  const read = vi.spyOn(api, "remote").mockResolvedValue(view);
  const change = vi.spyOn(api, "changeRemote").mockResolvedValue(view);
  render(<><PhonesCard run={run} /><DialogHost /></>);
  return { read, change };
}

it("needs a relay before it can be turned on", async () => {
  const { change } = show(OFF);
  expect((await screen.findByRole("switch", { name: "Use from a phone" }) as HTMLButtonElement).disabled).toBe(true);
  const relay = screen.getByRole("textbox", { name: "Relay" });
  fireEvent.change(relay, { target: { value: "relay.example.com" } });
  fireEvent.blur(relay);
  await waitFor(() => expect(change).toHaveBeenCalledWith({ relay: "relay.example.com" }));
});

it("shows a code until a phone used it", async () => {
  const { read } = show(ON);
  vi.spyOn(api, "invitePhone").mockResolvedValue({ url: "https://x/#k", expires_at: Date.now() / 1000 + 600, code: ["10", "01"] });
  fireEvent.click(await screen.findByRole("button", { name: "Pair a phone" }));
  expect(await screen.findByRole("img", { name: "Code to pair a phone" })).toBeTruthy();
  read.mockResolvedValue({ ...ON, devices: [PHONE] });
  await waitFor(() => expect(screen.queryByRole("img", { name: "Code to pair a phone" })).toBeNull(), { timeout: 4000 });
  expect(screen.getByText("iPhone · Safari")).toBeTruthy();
});

it("removes a phone after asking", async () => {
  show({ ...ON, devices: [PHONE] });
  const remove = vi.spyOn(api, "removePhone").mockResolvedValue(ON);
  fireEvent.click(await screen.findByRole("button", { name: "Remove iPhone · Safari" }));
  expect(remove).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole("button", { name: "Confirm" }));
  await waitFor(() => expect(remove).toHaveBeenCalledWith("p1"));
});
