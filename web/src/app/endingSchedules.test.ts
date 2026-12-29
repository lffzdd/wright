import { expect, it } from "vitest";
import { endingSchedules } from "./endingSchedules";

it("names only what still goes on in that conversation", () => {
  expect(endingSchedules([
    { name: "CI", action: "here", session_id: "a", status: "active" },
    { name: "Build", action: "here", session_id: "a", status: "paused" },
    { name: "Done", action: "here", session_id: "a", status: "completed" },
    { name: "Other talk", action: "here", session_id: "b", status: "active" },
    { name: "Reminder", action: "notify", session_id: "a", status: "active" },
  ], "a")).toEqual(["CI", "Build"]);
});
