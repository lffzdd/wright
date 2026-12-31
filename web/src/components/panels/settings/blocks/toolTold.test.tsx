import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../../../api";
import { setLocale } from "../../../../i18n";
import { PromptRow } from "./PromptRow";
import { ToolTold } from "./ToolTold";

const parameters = {
  type: "object", required: ["steps"],
  properties: {
    steps: {
      type: "array", minItems: 1, description: "The plan",
      items: { type: "object", required: ["title"], properties: {
        title: { type: "string" }, status: { type: "string", enum: ["pending", "done"], default: "pending" },
      } },
    },
    wait: { type: "integer", minimum: 1, maximum: 600 },
    where: { anyOf: [{ type: "string" }, { type: "null" }], description: "A place" },
  },
};

beforeEach(() => {
  setLocale("en");
  window.localStorage.clear();
  vi.spyOn(api, "toolText").mockResolvedValue({ name: "plan", description: "Keep a plan.", parameters, on_demand: false });
});

afterEach(cleanup);

it("lists the parameters, those inside a list too, and leaves as sent what words cannot say", async () => {
  const { container } = render(<ToolTold name="plan" projectId="p" />);
  await screen.findByText("Keep a plan.");
  const rows = [...container.querySelectorAll(".tool-param")].map((row) => row.textContent);
  expect(rows).toEqual(["stepsrequiredlist", "titlerequiredtext", "statustext", "waitwhole number · 1 to 600", "where"]);
  expect(container.textContent).toContain("Default: pending");
  expect(container.querySelector("pre")?.textContent).toContain("anyOf");
});

it("shows the whole source and keeps to it for the next tool", async () => {
  const first = render(<ToolTold name="plan" projectId="p" />);
  fireEvent.click(await screen.findByRole("radio", { name: "Source" }));
  expect(JSON.parse(first.container.querySelector("pre")!.textContent!)).toEqual({
    name: "plan", description: "Keep a plan.", parameters,
  });
  first.unmount();
  render(<ToolTold name="other" projectId="p" />);
  await waitFor(() => expect(screen.getByRole("radio", { name: "Source" }).getAttribute("aria-checked")).toBe("true"));
});

it("opens what a block says in the prompt", async () => {
  const ask = vi.spyOn(api, "blockPrompt").mockResolvedValue({ id: "shell", text: "Ask before deleting." });
  render(<PromptRow id="shell" tokens={231} projectId="p" model="gpt-6-luna" />);
  expect(ask).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Instructions in the prompt" }));
  await screen.findByText("Ask before deleting.");
  expect(ask).toHaveBeenCalledWith("p", "shell", "gpt-6-luna");
});
