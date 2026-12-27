import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { setLocale } from "../../i18n";
import { GoneNotice } from "./GoneNotice";

it("says that the session can only be read, and offers a new one", () => {
  setLocale("en");
  const start = vi.fn();
  render(<GoneNotice onNewSession={start} />);
  expect(screen.getByRole("status").textContent).toContain("can only be read");
  fireEvent.click(screen.getByRole("button", { name: "New session" }));
  expect(start).toHaveBeenCalledOnce();
});
