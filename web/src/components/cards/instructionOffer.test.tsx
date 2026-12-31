import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, it } from "vitest";
import { WorksContext } from "../../app/useWorks";
import type { Work, WorkPatch } from "../../types";
import { changed, changedLines, unchanged, type InstructionChange } from "../works/instructionChange";
import { InstructionOffer, proposedChange } from "./InstructionOffer";

afterEach(cleanup);
const text = "You answer letters.\n\n- Under 120 words.\n- Be polite.";
const change = (old: string, now: string): InstructionChange => ({ work: "letters", old, new: now });

it("reads a proposal only from an answer that names the work", () => {
  expect(proposedChange("suggest_instructions", { work: "letters", old: "", new: "Sign." })).toEqual(change("", "Sign."));
  expect(proposedChange("suggest_instructions", undefined)).toBeNull();
  expect(proposedChange("read", { work: "letters", new: "Sign." })).toBeNull();
});

it("adds, replaces and takes out, and goes back", () => {
  for (const [one, after] of [
    [change("", "Sign with $& Co."), `${text}\n- Sign with $& Co.`],
    [change("Under 120 words.", "Under 60 words."), text.replace("120", "60")],
    [change("- Be polite.", ""), "You answer letters.\n\n- Under 120 words."],
  ] as const) {
    expect(changed(text, one)).toBe(after);
    expect(unchanged(after, one)).toBe(text);
    expect(unchanged(text, one)).toBeNull();
    expect(changed(after, one)).toBeNull();
  }
  expect(changed("", change("", "Sign."))).toBe("Sign.");
  expect(changed("a a", change("a", "b"))).toBeNull();
  // The new text holds the old one.
  const longer = change("Be polite.", "Be polite. Sign.");
  const after = changed(text, longer) ?? "";
  expect(unchanged(after, longer)).toBe(text);
  expect(changed(after, longer)).toBeNull();
});

it("shows only the lines that differ", () => {
  expect(changedLines(text, text.replace("120", "60"))).toBe("-- Under 120 words.\n+- Under 60 words.");
  expect(changedLines("", "Sign.")).toBe("+Sign.");
  expect(changedLines("A\nkeep\nB", "C\nkeep\nD")).toBe("-A\n+C\n-B\n+D");
});

function Host({ start, proposal }: { start: string; proposal: InstructionChange }) {
  const [work, setWork] = useState({ id: "letters", name: "Letters", icon: "mail", color: "blue", instructions: start } as Work);
  const save = async (_: string, values: WorkPatch) => { setWork({ ...work, ...values }); return true; };
  return <WorksContext value={{ find: (id) => id === work.id ? work : undefined, save }}>
    <InstructionOffer change={proposal} /><output>{work.instructions}</output></WorksContext>;
}

it("changes the work with a click and takes it back with another", async () => {
  render(<Host start={text} proposal={change("Under 120 words.", "Under 60 words.")} />);
  const kept = () => screen.getAllByRole("status").find((item) => item.tagName === "OUTPUT")?.textContent;
  fireEvent.click(screen.getByRole("button", { name: "Always do it this way" }));
  await screen.findByText("In its instructions");
  expect(kept()).toContain("60 words");
  fireEvent.click(screen.getByRole("button", { name: "Take it back" }));
  await screen.findByRole("button", { name: "Always do it this way" });
  expect(kept()).toBe(text);
});

it("puts a line back where it was", async () => {
  render(<Host start={text} proposal={change("Under 120 words.", "")} />);
  fireEvent.click(screen.getByRole("button", { name: "Always do it this way" }));
  fireEvent.click(await screen.findByRole("button", { name: "Take it back" }));
  await screen.findByRole("button", { name: "Always do it this way" });
  expect(document.querySelector("output")?.textContent).toBe(text);
});

it("has no button once the instructions are others or the work is gone", () => {
  render(<><Host start="Else." proposal={change("Under 120 words.", "Under 60 words.")} />
    <Host start={text} proposal={{ ...change("", "x"), work: "gone" }} /></>);
  expect(screen.queryByRole("button")).toBeNull();
  screen.getByText("The instructions have been changed since.");
  screen.getByText("This preset is no longer there.");
});
