import { expect, it } from "vitest";
import { formatSize } from "./values";

it("goes to the next unit instead of showing 1024.0 KB", () => {
  const megabyte = 1024 * 1024;
  expect([12, 1024, megabyte - 60, megabyte - 10, megabyte].map(formatSize))
    .toEqual(["12 B", "1.0 KB", "1023.9 KB", "1.0 MB", "1.0 MB"]);
});
