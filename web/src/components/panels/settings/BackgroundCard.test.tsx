import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../../api";
import type { BackgroundView } from "../../../types";
import { DialogHost } from "../../ui/dialogs";
import { BackgroundCard } from "./BackgroundCard";
import type { Run } from "./useRuntimeSettings";

const OFF: BackgroundView = { available: true, running: false, serves_this_page: false, at_login: false };
const run: Run = (work) => work();

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

function show(view: BackgroundView) {
  vi.spyOn(api, "background").mockResolvedValue(view);
  const change = vi.spyOn(api, "changeBackground").mockResolvedValue(view);
  render(<><BackgroundCard run={run} /><DialogHost /></>);
  return change;
}

it("starts the console and sets the start at login", async () => {
  const change = show(OFF);
  fireEvent.click(await screen.findByRole("switch", { name: "Always running" }));
  await waitFor(() => expect(change).toHaveBeenCalledWith({ running: true }));
  fireEvent.click(screen.getByRole("switch", { name: "Start when I log in" }));
  await waitFor(() => expect(change).toHaveBeenCalledWith({ at_login: true }));
});

it("asks before it closes its own page", async () => {
  const change = show({ ...OFF, running: true, serves_this_page: true });
  fireEvent.click(await screen.findByRole("switch", { name: "Always running" }));
  expect(await screen.findByText(/It serves this page/)).toBeTruthy();
  expect(change).not.toHaveBeenCalled();
});

it("shows nothing where the system has no background", async () => {
  show({ ...OFF, available: false });
  await waitFor(() => expect(api.background).toHaveBeenCalled());
  expect(screen.queryByRole("switch")).toBeNull();
});
