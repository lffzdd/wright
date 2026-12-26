import { act, renderHook } from "@testing-library/react";
import { expect, it } from "vitest";
import { LOCAL_DRAFT, useDrafts } from "./useDrafts";

it("keeps what was typed before the project was known", () => {
  const { result } = renderHook(() => useDrafts());
  act(() => result.current.updateDraft(LOCAL_DRAFT, (draft) => ({ ...draft, prompt: "typed early" })));

  act(() => result.current.adoptLocalDraft("draft:p"));

  expect(result.current.draftFor("draft:p").prompt).toBe("typed early");
  expect(result.current.draftFor(LOCAL_DRAFT).prompt).toBe("");
});
