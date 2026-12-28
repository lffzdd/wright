import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../../api";
import type { PermissionRuleRow, UserBrowserView } from "../../../types";
import type { PermissionDefaultsState } from "./resources";
import { UserBrowserCard } from "./UserBrowserCard";
import type { Run } from "./useRuntimeSettings";

const NONE: UserBrowserView = {
  available: true, support: "", folder: "/home/me/.wright/browser/extension", browsers: [], connected: [],
};
const run: Run = (work) => work();

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.useRealTimers(); });

function show(rules: Partial<PermissionRuleRow>[] = []) {
  const removeRule = vi.fn().mockResolvedValue(true);
  const permissions = { data: { rules }, removeRule } as unknown as PermissionDefaultsState;
  render(<UserBrowserCard run={run} permissions={permissions} />);
  return removeRule;
}

it("sets up the browser and notices when the extension has connected", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const read = vi.spyOn(api, "userBrowser").mockResolvedValue(NONE);
  vi.spyOn(api, "setUpUserBrowser").mockResolvedValue({ ...NONE, browsers: ["Chrome"] });
  show();
  fireEvent.click(await screen.findByRole("button", { name: "Set up" }));
  expect(await screen.findByText(NONE.folder)).toBeTruthy();
  read.mockResolvedValue({ ...NONE, browsers: ["Chrome"], connected: ["Google Chrome"] });
  await vi.advanceTimersByTimeAsync(2100);
  await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Connected: Google Chrome"));
  expect(screen.queryByText(NONE.folder)).toBeNull();
});

it("says so when there is no browser to set up", async () => {
  vi.spyOn(api, "userBrowser").mockResolvedValue(NONE);
  vi.spyOn(api, "setUpUserBrowser").mockResolvedValue(NONE);
  show();
  fireEvent.click(await screen.findByRole("button", { name: "Set up" }));
  expect((await screen.findByRole("alert")).textContent).toContain("No supported browser");
});

it("lists the allowed websites and takes one back", async () => {
  vi.spyOn(api, "userBrowser").mockResolvedValue({ ...NONE, browsers: ["Chrome"], connected: ["Google Chrome"] });
  const removeRule = show([
    { id: "a", effect: "allow", scope: "user", text: "user_browser(github.com)" },
    { id: "b", effect: "deny", scope: "user", text: "user_browser(bank.example)" },
    { id: "c", effect: "allow", scope: "user", text: "shell(ls)" },
  ]);
  fireEvent.click(await screen.findByRole("button", { name: "Stop allowing github.com" }));
  expect(removeRule).toHaveBeenCalledWith("user", "a");
  expect(screen.queryByText("bank.example")).toBeNull();
});
