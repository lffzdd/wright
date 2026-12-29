import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import type { BlockView } from "../../../../types";
import { BlockCost } from "./BlockCards";
import { filesText, InstructionFiles } from "./InstructionFiles";

const files = [
  { path: "/home/me/.wright/AGENTS.md", personal: true, tokens: 20 },
  { path: "/work/tea/AGENTS.md", personal: false, tokens: 2400 },
];
const block = { id: "project", group: "knowledge", tokens: 0, prompt_tokens: 0, tools: [], switch: "", needs: "",
  files: [] } satisfies BlockView;

it("says which files the instructions come from, and what each costs", () => {
  expect(filesText(files, (key) => key === "web.blocks.files_own" ? "Yours" : ", ")).toBe("Yours, tea/AGENTS.md");
  render(<ul><InstructionFiles files={files} /></ul>);
  expect(screen.getByTitle("/work/tea/AGENTS.md").textContent).toBe("tea/AGENTS.md2,400");
});

it("says so where there are none", () => {
  render(<BlockCost block={block} />);
  expect(screen.getByText("No instruction files here")).toBeTruthy();
});
