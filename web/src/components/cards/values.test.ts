import { expect, it } from "vitest";
import { formatSize, webSubject } from "./values";

it("goes to the next unit instead of showing 1024.0 KB", () => {
  const megabyte = 1024 * 1024;
  expect([12, 1024, megabyte - 60, megabyte - 10, megabyte].map(formatSize))
    .toEqual(["12 B", "1.0 KB", "1023.9 KB", "1.0 MB", "1.0 MB"]);
});

it("names the address of a web request, and what it does there unless it reads", () => {
  expect(webSubject({ url: "https://a.example/x", method: "GET" })).toBe("https://a.example/x");
  expect(webSubject({ url: "https://a.example/x", method: "post" })).toBe("POST https://a.example/x");
  expect(webSubject({ method: "POST" })).toBe("");
});
