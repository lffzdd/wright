import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ContextRequestDialog } from "./ContextRequest";
import { ItemContent } from "./ItemContent";

afterEach(cleanup);

it("shows the text as it is sent, under the fields around it", () => {
  const sent = '{"ok": true, "data": "one\\ntwo"}';
  render(<ItemContent item={{ label: "read", tokens: 5, frame: "role: tool · tool_call_id: c1", content: sent }} />);
  expect(screen.getByText("role: tool · tool_call_id: c1")).toBeTruthy();
  expect(document.querySelector("pre")?.textContent).toBe(sent);
});

it("shows the pictures of a message and of a tool, and says what is not sent", () => {
  render(<ItemContent sessionId="s" item={{ label: "Image", tokens: 5, pictures: [
    { attachment: "att_1" }, { artifact: "art_1", text: "Tool output image art_1" },
  ] }} />);
  expect([...document.querySelectorAll("img")].map((image) => image.getAttribute("src"))).toEqual([
    "/api/v1/sessions/s/attachments/att_1/thumbnail", "/api/v1/sessions/s/artifacts/art_1",
  ]);
  screen.getByText("Tool output image art_1");
  cleanup();
  render(<ItemContent item={{ label: "Reasoning", tokens: 5, content: "Hm", unsent: true }} />);
  screen.getByText(/not sent to the current provider/);
});

it("opens the request parameters above the request", async () => {
  const load = vi.fn().mockResolvedValue({
    items: [], tokens: 0, params: { model: "gpt-6-luna", reasoning: { effort: "high" } },
  });
  render(<ContextRequestDialog load={load} label={(id) => id} onClose={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: /Request parameters/ }));
  expect(document.querySelector(".ctx-content pre")?.textContent).toContain('"effort": "high"');
});
