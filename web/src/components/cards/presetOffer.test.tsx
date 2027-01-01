import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { WorksContext } from "../../app/useWorks";
import { PresetOffer, proposedPreset } from "./PresetOffer";

afterEach(cleanup);

it("reads what the preset is to do from the answer only", () => {
  expect(proposedPreset("suggest_preset", { wish: "Answer letters" })).toBe("Answer letters");
  expect(proposedPreset("suggest_preset", undefined)).toBeNull();
  expect(proposedPreset("read", { wish: "Answer letters" })).toBeNull();
  expect(proposedPreset("suggest_preset", { wish: "" })).toBe("");
});

it("begins it with a click, and says where to on a phone", () => {
  const begin = vi.fn();
  const card = (start?: typeof begin) => <WorksContext value={{ find: () => undefined, save: vi.fn(), begin: start }}>
    <PresetOffer wish="Answer letters" /></WorksContext>;
  const { rerender } = render(card(begin));
  fireEvent.click(screen.getByRole("button", { name: "Put it together" }));
  expect(begin).toHaveBeenCalledWith("Answer letters");
  rerender(<WorksContext value={{ find: () => undefined, save: vi.fn(), begin }}><PresetOffer wish="" /></WorksContext>);
  fireEvent.click(screen.getByRole("button", { name: "Begin" }));
  expect(begin).toHaveBeenLastCalledWith("");
  rerender(card());
  expect(screen.queryByRole("button")).toBeNull();
  expect(screen.getByText("Open Wright on your computer to put it together.")).toBeTruthy();
});
