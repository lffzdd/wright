import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { FolderChoice } from "./FolderChoice";

afterEach(cleanup);

const shop = { project_id: "shop", name: "shop", root: "/work/shop" };
const chat = { project_id: "chat-1", name: "No folder", root: "", chat: true };
const open = () => fireEvent.click(screen.getByRole("button", { name: "Folder to work in" }));

it("makes the place without a folder the first time, and goes back to it afterwards", () => {
  const onPick = vi.fn();
  const onNone = vi.fn();
  const { rerender } = render(<FolderChoice rows={[shop]} current="shop" name="shop" onPick={onPick} onNone={onNone} />);
  open();
  expect(screen.getByRole("menuitemradio", { name: /^shop/ }).getAttribute("aria-checked")).toBe("true");
  fireEvent.click(screen.getByRole("menuitemradio", { name: /^No folder/ }));
  expect(onNone).toHaveBeenCalledOnce();

  rerender(<FolderChoice rows={[shop, chat]} current="shop" name="shop" onPick={onPick} onNone={onNone} />);
  open();
  fireEvent.click(screen.getByRole("menuitemradio", { name: /^No folder/ }));
  expect(onPick).toHaveBeenCalledExactlyOnceWith("chat-1");
  expect(onNone).toHaveBeenCalledOnce();

  rerender(<FolderChoice rows={[shop, chat]} current="chat-1" name="No folder" onPick={onPick} />);
  expect(screen.getByRole("button", { name: "Folder to work in" }).textContent).toBe("No folder");
});
