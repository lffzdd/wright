import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { setLocale } from "../../i18n";
import { SessionFileList } from "./SessionFileList";

beforeEach(() => setLocale("en"));
afterEach(() => { cleanup(); });

it("steps a tool's button back through every call, newest first, then wraps", () => {
  const showCall = vi.fn();
  render(<SessionFileList files={[{
    path: "src/a.py", access: "read", tools: { read: 3 }, last_calls: { read: "c5" }, calls: { read: ["c1", "c3", "c5"] },
  }]} dirPaths={new Set()} accessCounts={{ "src/a.py": 3 }} canRead projectName="p" showCall={showCall}
  openFile={() => undefined} reveal={() => undefined} />);
  const button = screen.getByTitle(/click again for the one before \(3 in all\)/);
  for (let index = 0; index < 4; index += 1) fireEvent.click(button);
  expect(showCall.mock.calls.map(([id]) => id)).toEqual(["c5", "c3", "c1", "c5"]);
});
