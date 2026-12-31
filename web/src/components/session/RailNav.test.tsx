import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useRailRows } from "../../app/useRailRows";
import { setLocale } from "../../i18n";
import type { RuntimeSettingsView } from "../../types";
import { RailNav } from "./RailNav";

beforeEach(() => setLocale("en"));
afterEach(cleanup);

function Rail({ chosen = null, choose = vi.fn(), knowledge = true, phone = false }: {
  chosen?: string[] | null; choose?: (rows: string[]) => void; knowledge?: boolean; phone?: boolean;
}) {
  const settingsView = { settings: [{ key: "knowledge.enabled", value: knowledge }] } as unknown as RuntimeSettingsView;
  const rail = useRailRows({ layout: { sidebarRows: chosen, chooseSidebarRows: choose }, settingsView, phone,
    selectedProjectId: "", away: false });
  return <aside onContextMenu={rail.onContextMenu}>
    <nav><RailNav page="tools" counts={rail.counts} rows={rail.rows} onPage={vi.fn()} onSettings={vi.fn()} /></nav>{rail.menu}
  </aside>;
}
const rows = () => [...document.querySelectorAll(".nav-row")].map((row) => row.textContent);

it("starts with three rows, and a right click adds others in their order", () => {
  const choose = vi.fn();
  render(<Rail choose={choose} />);
  expect(rows()).toEqual(["Tools", "Presets", "Schedules"]);
  fireEvent.contextMenu(screen.getByRole("navigation"));
  fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Memory" }));
  expect(choose).toHaveBeenCalledExactlyOnceWith(["tools", "works", "schedules", "memory"]);
});

it("leaves out what is turned off, also from the menu", () => {
  render(<Rail chosen={["tools", "knowledge"]} knowledge={false} />);
  expect(rows()).toEqual(["Tools"]);
  fireEvent.contextMenu(screen.getByRole("navigation"));
  expect(screen.queryByRole("menuitemcheckbox", { name: "Knowledge base" })).toBeNull();
});

it("shows a phone what it can change, and nothing to choose", () => {
  render(<Rail phone chosen={["memory"]} />);
  expect(rows()).toEqual(["Schedules"]);
  fireEvent.contextMenu(screen.getByRole("navigation"));
  expect(screen.queryByRole("menu")).toBeNull();
});
