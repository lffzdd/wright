import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { emptyDraft } from "../composer/draft";
import { WelcomePane } from "./WelcomePane";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("WelcomePane", () => {
  it("lets the model be picked before the session exists", () => {
    const onModel = vi.fn();
    render(<WelcomePane draftKey="draft:p" draft={emptyDraft()} updateDraft={() => undefined} projectName="p"
      railToggle={null} branchChip={null} git={false} workLabel="/p"
      composer={{ projectId: null, models: ["model-a", "model-b"], currentModel: "model-a", onModel,
        interactionMode: "agent", permissionMode: "default", onPolicy: async () => undefined,
        submit: async () => "accepted" }} />);
    fireEvent.click(screen.getByRole("button", { name: "Model" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: /model-b/ }));
    expect(onModel).toHaveBeenCalledWith("model-b");
  });
});
