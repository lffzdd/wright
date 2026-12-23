import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { setLocale } from "../../i18n";
import type { Interaction } from "../../types";
import { PermissionApproval } from "./approval";

const request: Interaction = {
  request_id: "ask", kind: "permission", tool_name: "create_pull_request", subject: "gh pr create",
  operation: "network_write, publish", reason_code: "permission.publish", risk_flags: ["network_write"],
  risk_level: "elevated", preview: "plain text for other interfaces",
  choices: [
    { id: "allow_once", label: "Allow once", scope: "", persistence: "" },
    { id: "deny", label: "Deny", scope: "", persistence: "" },
  ],
  publication: {
    kind: "pull_request", remote: "origin", url: "git@github.com:team/app.git", configured_url: "gh:team/app",
    branch: "feature", commit: "a".repeat(40), commit_count: 3, commits: [{ sha: "a".repeat(40), subject: "add it" }],
    repository: "github.com/team/app", base: "main", head: "team:feature", title: "Add <b>it</b>",
    body: "First line\nLast line", draft: true,
  },
};

beforeEach(() => setLocale("en"));
afterEach(cleanup);

it("shows the whole pull request and answers once", async () => {
  const respond = vi.fn().mockResolvedValue(true);
  render(<PermissionApproval sessionId="s" interaction={request} respond={respond} />);
  expect(screen.getByRole("heading", { name: "Wright wants to open a pull request" })).toBeTruthy();
  const text = document.querySelector(".approval-publication")?.textContent ?? "";
  for (const part of ["Add <b>it</b>", "github.com/team/app", "main", "team:feature", "git@github.com:team/app.git",
    "gh:team/app", "feature", "a".repeat(40), "add it", "and 2 older ones", "First line\nLast line", "Opens as a draft"]) {
    expect(text).toContain(part);
  }
  expect(screen.queryByText("plain text for other interfaces")).toBeNull();
  expect(screen.queryByText("More options")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /Allow once/i }));
  await waitFor(() => expect(respond).toHaveBeenCalledWith("ask", "allow_once"));
});

it("describes a push in Chinese", () => {
  setLocale("zh-CN");
  const publication = { ...request.publication!, kind: "push" as const, new_branch: true };
  render(<PermissionApproval sessionId="s" interaction={{ ...request, publication }} respond={vi.fn()} />);
  expect(screen.getByRole("heading", { name: "Wright 想推送一个分支" })).toBeTruthy();
  expect(document.querySelector(".approval-publication")?.textContent).toContain("远程还没有");
  expect(screen.queryByText("标题")).toBeNull();
});

it("remembers the destination", async () => {
  const respond = vi.fn().mockResolvedValue(true);
  const resource = { kind: "publication", tool_name: "create_pull_request", pattern: "github.com/team/app" };
  const choices = [
    request.choices![0],
    { id: "allow_session_publication", label: "Session", scope: "", persistence: "", lifetime: "session", resource_kind: "publication", resource },
    { id: "allow_project_publication", label: "Project", scope: "", persistence: "", lifetime: "project", resource_kind: "publication", resource },
    request.choices![1],
  ];
  render(<PermissionApproval sessionId="s" interaction={{ ...request, choices }} respond={respond} />);
  fireEvent.click(screen.getByRole("button", { name: /pull requests in this repository/i }));
  await waitFor(() => expect(respond).toHaveBeenCalledWith("ask", "allow_session_publication"));
});
