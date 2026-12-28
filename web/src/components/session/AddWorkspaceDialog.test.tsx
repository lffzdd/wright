import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import { AddWorkspaceDialog } from "./AddWorkspaceDialog";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("clones into the folder that is shown, and stays open with the reason when that fails", async () => {
  vi.spyOn(api, "folders").mockResolvedValue({
    path: "/home/me/code", parent: "/home/me", home: "/home/me", git: false, entries: [], truncated: false,
  });
  const register = vi.fn().mockRejectedValueOnce(new Error("wants a sign-in")).mockResolvedValueOnce(undefined);
  const close = vi.fn();
  render(<AddWorkspaceDialog close={close} register={register} />);
  const address = await screen.findByLabelText("Or clone a Git repository into this folder");
  fireEvent.change(address, { target: { value: " https://github.com/o/r " } });
  fireEvent.click(screen.getByRole("button", { name: "Clone" }));
  expect((await screen.findByRole("alert")).textContent).toBe("wants a sign-in");
  expect(register).toHaveBeenCalledWith("/home/me/code", "https://github.com/o/r");
  expect(close).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Clone" }));
  await waitFor(() => expect(close).toHaveBeenCalled());
});
