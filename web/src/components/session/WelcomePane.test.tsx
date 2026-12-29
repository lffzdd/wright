import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ModelOverview, Work } from "../../types";
import { emptyDraft } from "../composer/draft";
import { noRuns } from "../works/testRuns";
import { WelcomePane } from "./WelcomePane";

const work: Work = {
  id: "wright", name: "Wright", description: "", icon: "cube", color: "gray", instructions: "", instruction_tokens: 0,
  model: "", effort: "", blocks: null, works: [], knowledge: [], mention_tokens: 0, starters: [{ title: "Explain this codebase", prompt: "Explain it" }],
  builtin: true, changed: false,
};

const nothing = {
  recent: { sessions: [], openSession: async () => undefined, runs: noRuns() }, onError: () => undefined,
};

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("WelcomePane", () => {
  it("lets the model be picked before the session exists", () => {
    const onModel = vi.fn();
    render(<WelcomePane work={work} {...nothing} draftKey="draft:p" draft={emptyDraft()} updateDraft={() => undefined} projectName="p"
      railToggle={null} branchChip={null} git={false} workLabel="/p"
      composer={{ projectId: null, models: ["model-a", "model-b"], currentModel: "model-a", onModel,
        interactionMode: "agent", permissionMode: "default", onPolicy: async () => undefined,
        submit: async () => "accepted" }} />);
    fireEvent.click(screen.getByRole("button", { name: "Model" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: /model-b/ }));
    expect(onModel).toHaveBeenCalledWith("model-b");
  });

  const overview = { providers: [], models: [], config: { path: "", error: "" }, templates: [] } as unknown as ModelOverview;
  const pane = (updateDraft: () => void, onManageModels: () => void, currentModel = "") => <WelcomePane work={work} {...nothing}
    draftKey="draft:p" draft={{ ...emptyDraft(), phase: "rejected", reason: "No model" }} updateDraft={updateDraft}
    projectName="p" railToggle={null} branchChip={null} git={false} workLabel="/p"
    composer={{ projectId: null, models: [], currentModel, onModel: vi.fn(), modelOverview: overview, onManageModels,
      interactionMode: "agent", permissionMode: "default", onPolicy: async () => undefined, submit: async () => "rejected" }} />;

  it("offers to connect a model while there is none, also next to the refused message", () => {
    const onManageModels = vi.fn();
    const updateDraft = vi.fn();
    const { rerender } = render(pane(updateDraft, onManageModels));
    expect(screen.queryByText("Explain this codebase")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Connect a model" }));
    fireEvent.click(screen.getByRole("button", { name: "Model settings" }));
    expect(onManageModels).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("button", { name: "Model" }).textContent).toContain("Choose a model");
    expect(updateDraft).not.toHaveBeenCalled();

    rerender(pane(updateDraft, onManageModels, "openai/a"));
    expect(updateDraft).toHaveBeenCalledOnce();
  });
});
