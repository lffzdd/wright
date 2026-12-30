import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { LOCAL_DRAFT, useDrafts } from "./useDrafts";

afterEach(() => sessionStorage.clear());

it("keeps what was typed before the project was known", () => {
  const { result } = renderHook(() => useDrafts());
  act(() => result.current.updateDraft(LOCAL_DRAFT, (draft) => ({ ...draft, prompt: "typed early" })));

  act(() => result.current.adoptLocalDraft("draft:p"));

  expect(result.current.draftFor("draft:p").prompt).toBe("typed early");
  expect(result.current.draftFor(LOCAL_DRAFT).prompt).toBe("");
});

it("keeps a key pressed just as the project arrives", () => {
  const { result } = renderHook(() => useDrafts());

  act(() => {
    result.current.adoptLocalDraft("draft:p");
    result.current.updateDraft(LOCAL_DRAFT, (draft) => ({ ...draft, prompt: "typed early" }));
  });

  expect(result.current.draftFor("draft:p").prompt).toBe("typed early");
});

it("persists unsent drafts across remounts and clears them on reset", () => {
  const first = renderHook(() => useDrafts());
  act(() => first.result.current.updateDraft("s-1", (draft) => ({ ...draft, prompt: "keep me", command: "/plan" })));
  first.unmount();

  const second = renderHook(() => useDrafts());
  expect(second.result.current.draftFor("s-1").prompt).toBe("keep me");
  expect(second.result.current.draftFor("s-1").command).toBe("/plan");

  act(() => second.result.current.resetDraft("s-1"));
  second.unmount();

  const third = renderHook(() => useDrafts());
  expect(third.result.current.draftFor("s-1").prompt).toBe("");
});

it("takes what was typed along to another folder, but not what belongs to the first one", () => {
  const { result } = renderHook(() => useDrafts());
  const file = { kind: "file" as const, path: "a.py", name: "a.py", project_id: "a" };
  act(() => result.current.updateDraft("draft:a", (now) => (
    { ...now, prompt: "Plan the trip", references: [file], environment: "worktree" })));
  act(() => result.current.moveDraft("draft:a", "draft:b"));
  expect(result.current.draftFor("draft:b")).toMatchObject({ prompt: "Plan the trip", references: [], environment: "local" });
  expect(result.current.draftFor("draft:a").prompt).toBe("");
  // Nothing typed here leaves what waits there alone.
  act(() => result.current.moveDraft("draft:a", "draft:b"));
  expect(result.current.draftFor("draft:b").prompt).toBe("Plan the trip");
});
