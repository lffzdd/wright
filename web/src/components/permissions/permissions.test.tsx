import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError, api } from "../../api";
import { setLocale } from "../../i18n";
import type { EffectivePolicy, Grants, Interaction } from "../../types";
import { InteractionCard } from "../cards/InteractionCard";
import { PermissionGrants, PermissionsPanel } from "./permissions";
import { DIGIT_ARM_MS, describeChoice, quickChoice } from "./approval";
import { quickLabel } from "./approvalChoices";
import { describeGrant } from "./permissions";
import { commandRuleDetails } from "./permission-resource";
import { SubagentContext } from "../timeline/subagentIndex";

const choices: Interaction["choices"] = [
  { id: "allow_once", label: "Once", scope: "/project/a", persistence: "", lifetime: "once" },
  { id: "allow_project_rule", label: "Project", scope: "/project/a", persistence: "", lifetime: "project", resource_kind: "file", operations: ["file_read", "file_write"] },
  { id: "allow_project_directory_write", label: "Project", scope: "/project", persistence: "", lifetime: "project", resource_kind: "directory", operations: ["file_read", "file_write"] },
  { id: "allow_user_rule", label: "User", scope: "/project/a", persistence: "", lifetime: "user", resource_kind: "file", operations: ["file_read", "file_write"] },
  { id: "deny", label: "Deny", scope: "", persistence: "" },
];
const grants: Grants = { effective_policy: [], version: "revision-a", grants: [{ id: "stable", source: "project", lifetime: "project", resource_kind: "file", target: "/project/a", operations: ["file_read"], recursive: false, tool: "*", version: "revision-a" }], sandbox: { available: false, state: "setup_required", provider: "Windows", platform: "win32" } };
beforeEach(() => setLocale("en"));
afterEach(() => { cleanup(); vi.restoreAllMocks(); setLocale("en"); });

it("offers the narrowest useful session rule as a one-click choice", async () => {
  const respond = vi.fn().mockResolvedValue(true);
  const sessionChoices: Interaction["choices"] = [
    ...(choices ?? []).slice(0, 1),
    { id: "allow_session_rule", label: "Session", scope: "/project/src/a.ts", persistence: "", lifetime: "session", resource_kind: "file", operations: ["file_read", "file_write"] },
    { id: "allow_session_directory_write", label: "Session", scope: "/project/src", persistence: "", lifetime: "session", resource_kind: "directory", operations: ["file_read", "file_write"] },
    ...(choices ?? []).slice(1),
  ];
  render(<InteractionCard sessionId="s" root="/project" interaction={{ request_id: "r", kind: "permission", tool_name: "edit", operation: "file_write", targets: ["/project/src/a.ts"], choices: sessionChoices }} respond={respond} />);
  expect(screen.getByText("Wright wants to change a file")).toBeTruthy();
  expect(document.querySelector(".perm-target")?.textContent).toBe("src/a.ts");
  fireEvent.click(screen.getByRole("button", { name: /Allow edits to everything in src\/ for this session/ }));
  await waitFor(() => expect(respond).toHaveBeenCalledWith("r", "allow_session_directory_write"));
});

it("suggests all edits in the project, and shows that folder as the picked one", async () => {
  const respond = vi.fn().mockResolvedValue(true);
  const folder = (id: string, scope: string, more = {}) => ({
    id, label: "", scope, persistence: "", lifetime: "session", resource_kind: "directory", operations: ["file_read", "file_write"], ...more,
  });
  render(<InteractionCard sessionId="s" root="/project" interaction={{
    request_id: "r", kind: "permission", tool_name: "edit", operation: "file_write", targets: ["/project/src/a.ts"],
    choices: [
      { id: "allow_once", label: "Once", scope: "", persistence: "", lifetime: "once" },
      folder("allow_session_directory_write", "/project/src"),
      folder("allow_session_directory_write_1", "/project", { whole_project: true }),
      { id: "deny", label: "Deny", scope: "", persistence: "" },
    ],
  }} respond={respond} />);
  const quick = screen.getByRole("button", { name: /Allow all edits in this project for this session/ });
  fireEvent.click(screen.getByText("More options"));
  const [radio] = screen.getAllByRole("radio") as HTMLInputElement[];
  expect(radio.checked).toBe(true);
  expect(radio.closest("label")?.textContent).toContain("All edits in this project for this session");
  fireEvent.click(quick);
  await waitFor(() => expect(respond).toHaveBeenCalledWith("r", "allow_session_directory_write_1"));
});

it("keeps outside-project access narrow: the quick rule is the single file", async () => {
  const respond = vi.fn().mockResolvedValue(true);
  render(<InteractionCard sessionId="s" root="/project" interaction={{
    request_id: "r", kind: "permission", tool_name: "read", operation: "file_read", targets: ["/etc/hosts"], risk_flags: ["reads_files", "path_outside_scope"],
    choices: [
      { id: "allow_once", label: "Once", scope: "", persistence: "", lifetime: "once" },
      { id: "allow_session_rule", label: "", scope: "/etc/hosts", persistence: "", lifetime: "session", resource_kind: "file", operations: ["file_read"] },
      { id: "allow_session_directory_read", label: "", scope: "/etc", persistence: "", lifetime: "session", resource_kind: "directory", operations: ["file_read"] },
      { id: "deny", label: "Deny", scope: "", persistence: "" },
    ],
  }} respond={respond} />);
  expect(screen.getByText("Outside this project")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /Allow reads of \/etc\/hosts for this session/ }));
  await waitFor(() => expect(respond).toHaveBeenCalledWith("r", "allow_session_rule"));
});

it("requires an explicit selection for project authority and hides global authority", async () => {
  const respond = vi.fn().mockResolvedValue(true);
  render(<InteractionCard sessionId="s" interaction={{ request_id: "r", kind: "permission", choices }} respond={respond} />);
  expect(screen.queryByRole("radio")).toBeNull();
  fireEvent.click(screen.getByText("More options"));
  const radios = screen.getAllByRole("radio") as HTMLInputElement[];
  expect(radios).toHaveLength(2);
  expect(radios.every((radio) => !radio.checked)).toBe(true);
  expect(screen.queryByText(/in all projects/)).toBeNull();
  expect(screen.getByRole("button", { name: "Save and allow" })).toHaveProperty("disabled", true);
  fireEvent.click(radios[0]);
  fireEvent.click(screen.getByText("Save and allow"));
  await waitFor(() => expect(respond).toHaveBeenCalledWith("r", "allow_project_rule"));
});

it("uses server option IDs for explicit directory expansion and shows global rules only on request", async () => {
  const respond = vi.fn().mockResolvedValue(true);
  render(<InteractionCard sessionId="s" interaction={{ request_id: "r", kind: "permission", choices }} respond={respond} />);
  fireEvent.click(screen.getByText("More options"));
  fireEvent.click(screen.getByText("Show options for all projects"));
  expect(screen.getAllByRole("radio")).toHaveLength(3);
  fireEvent.click(screen.getByLabelText(/everything in \/project\//));
  fireEvent.click(screen.getByText("Save and allow"));
  await waitFor(() => expect(respond).toHaveBeenCalledWith("r", "allow_project_directory_write"));
});

it("offers higher directories in one row and saves the picked level", async () => {
  const respond = vi.fn().mockResolvedValue(true);
  const level = (id: string, scope: string) => ({ id, label: "", scope, persistence: "", lifetime: "session", resource_kind: "directory", operations: ["file_read"] });
  render(<InteractionCard sessionId="s" root="/project" interaction={{
    request_id: "r", kind: "permission", tool_name: "read", operation: "file_read", targets: ["/srv/shared/lib/a.py"], risk_flags: ["path_outside_scope"],
    choices: [
      { id: "allow_once", label: "Once", scope: "", persistence: "", lifetime: "once" },
      { id: "allow_session_rule", label: "", scope: "/srv/shared/lib/a.py", persistence: "", lifetime: "session", resource_kind: "file", operations: ["file_read"] },
      level("allow_session_directory_read", "/srv/shared/lib"),
      level("allow_session_directory_read_1", "/srv/shared"),
      { id: "deny", label: "Deny", scope: "", persistence: "" },
    ],
  }} respond={respond} />);
  fireEvent.click(screen.getByText("More options"));
  expect(screen.getAllByRole("radio")).toHaveLength(2);
  fireEvent.click(screen.getByRole("button", { name: "Directory to allow" }));
  expect(screen.getAllByRole("menuitemradio").map((option) => option.textContent)).toEqual(["/srv/shared/lib/", "/srv/shared/"]);
  fireEvent.click(screen.getByRole("menuitemradio", { name: "/srv/shared/" }));
  expect(screen.getByText(/everything in \/srv\/shared\//)).toBeTruthy();
  fireEvent.click(screen.getByText("Save and allow"));
  await waitFor(() => expect(respond).toHaveBeenCalledWith("r", "allow_session_directory_read_1"));
});

it("supports keyboard once approval and denial in Chinese", async () => {
  setLocale("zh-CN");
  const respond = vi.fn().mockResolvedValue(true);
  render(<InteractionCard sessionId="s" interaction={{ request_id: "r", kind: "permission", choices }} respond={respond} />);
  expect(screen.getByRole("button", { name: /拒绝/ })).toBeTruthy();
  fireEvent.keyDown(screen.getByRole("alert"), { key: "Enter", altKey: true });
  await waitFor(() => expect(respond).toHaveBeenCalledWith("r", "allow_once"));
});

it("names a file by its name on the button when its path is long", () => {
  const rule = (scope: string) => ({
    id: "f", label: "", scope, lifetime: "session", resource_kind: "file", operations: ["file_write"],
  }) as Parameters<typeof quickLabel>[0];
  expect(quickLabel(rule(`/var/${"long/way/".repeat(6)}notes.txt`), "/work")).toBe("edits to notes.txt for this session");
  expect(quickLabel(rule("/work/src/a.ts"), "/work")).toBe("edits to src/a.ts for this session");
});

it("answers with number keys once the card has been up long enough", async () => {
  let now = 1_000;
  vi.spyOn(Date, "now").mockImplementation(() => now);
  const respond = vi.fn().mockResolvedValue(true);
  const sessionChoices: Interaction["choices"] = [
    ...(choices ?? []).slice(0, 1),
    { id: "allow_session_rule", label: "Session", scope: "/project/src/a.ts", persistence: "", lifetime: "session", resource_kind: "file", operations: ["file_read", "file_write"] },
    ...(choices ?? []).slice(1),
  ];
  const card = (id: string) => <InteractionCard sessionId="s" root="/project" interaction={{ request_id: id, kind: "permission", tool_name: "edit", operation: "file_write", targets: ["/project/src/a.ts"], choices: sessionChoices }} respond={respond} />;
  render(card("r1"));
  // A digit typed just as the card takes focus does nothing.
  fireEvent.keyDown(screen.getByRole("alert"), { key: "1" });
  now += DIGIT_ARM_MS - 1;
  fireEvent.keyDown(screen.getByRole("alert"), { key: "1" });
  expect(respond).not.toHaveBeenCalled();
  now += 1;
  fireEvent.keyDown(screen.getByRole("alert"), { key: "2" });
  await waitFor(() => expect(respond).toHaveBeenCalledWith("r1", "allow_session_rule"));

  cleanup();
  render(card("r3"));
  now += DIGIT_ARM_MS;
  fireEvent.keyDown(screen.getByRole("alert"), { key: "3" });
  await waitFor(() => expect(respond).toHaveBeenCalledWith("r3", "deny"));
});

it("ignores number keys typed in a field or held with a modifier", async () => {
  let now = 1_000;
  vi.spyOn(Date, "now").mockImplementation(() => now);
  const respond = vi.fn().mockResolvedValue(true);
  render(<InteractionCard sessionId="s" root="/project" interaction={{ request_id: "r", kind: "permission", tool_name: "read", operation: "file_read", targets: ["/etc/hosts"], risk_flags: ["path_outside_scope"], choices }} respond={respond} />);
  now += DIGIT_ARM_MS;
  fireEvent.click(screen.getByText("More options"));
  fireEvent.keyDown(screen.getAllByRole("radio")[0], { key: "1" });
  fireEvent.keyDown(screen.getByRole("alert"), { key: "1", metaKey: true });
  fireEvent.keyDown(screen.getByRole("alert"), { key: "1", repeat: true });
  expect(respond).not.toHaveBeenCalled();
  fireEvent.keyDown(screen.getByRole("alert"), { key: "1" });
  await waitFor(() => expect(respond).toHaveBeenCalledWith("r", "allow_once"));
});

it("revokes by source, ID and expected version and refreshes conflicts", async () => {
  const update = vi.fn();
  vi.spyOn(api, "revokeGrant").mockRejectedValue(new ApiError("Permissions changed", 409, { ...grants, version: "revision-b", grants: [] }));
  vi.spyOn(api, "grants").mockResolvedValue({ ...grants, version: "revision-b", grants: [] });
  render(<PermissionGrants sessionId="s" grants={grants} update={update} includeManualAdd />);
  fireEvent.click(screen.getByRole("button", { name: "Revoke authorization for /project/a" }));
  await waitFor(() => expect(api.revokeGrant).toHaveBeenCalledWith("s", "stable", "project", "revision-a"));
  expect(await screen.findByRole("alert")).toHaveProperty("textContent", "Permissions changed. The latest state is shown; review it and retry.");
  await waitFor(() => expect(update).toHaveBeenCalledWith(expect.objectContaining({ version: "revision-b" })));
});

it("adds explicit resource access with project duration by default", async () => {
  const update = vi.fn();
  vi.spyOn(api, "addGrant").mockResolvedValue(grants);
  vi.spyOn(api, "grants").mockResolvedValue(grants);
  render(<PermissionGrants sessionId="s" grants={grants} update={update} includeManualAdd />);
  fireEvent.change(screen.getByLabelText("Resource path"), { target: { value: "/external/file" } });
  fireEvent.click(screen.getByRole("button", { name: "Add authorization" }));
  await waitFor(() => expect(api.addGrant).toHaveBeenCalledWith("s", { kind: "file", path: "/external/file", operations: ["file_read"] }, "project", "revision-a"));
  await waitFor(() => expect(screen.getByLabelText("Resource path")).toHaveProperty("value", ""));
  expect(screen.getByText("Authorization saved.").getAttribute("role")).toBe("status");
});

const shellInteraction: Interaction = {
  request_id: "shell", kind: "permission", tool_name: "shell", command: "echo hello", operation: "shell",
  risk_level: "review", risk_flags: ["executes_shell"], cwd: "/project",
  choices: [
    { id: "allow_once", label: "Once", scope: "This invocation only", persistence: "", lifetime: "once" },
    { id: "allow_session_rule", label: "Session", scope: "echo hello · /project", persistence: "", lifetime: "session", resource_kind: "shell", operations: ["shell"] },
    { id: "allow_session_sandbox_network", label: "Session", scope: "Sandbox network", persistence: "", lifetime: "session", resource_kind: "sandbox_network", operations: ["network_read", "network_write"] },
    { id: "allow_project_sandbox_network", label: "Project", scope: "Sandbox network", persistence: "", lifetime: "project", resource_kind: "sandbox_network", operations: ["network_read", "network_write"] },
    { id: "allow_once_network", label: "With network", scope: "This command only", persistence: "" },
    { id: "deny", label: "Deny", scope: "", persistence: "" },
  ],
};
const readyGrants: Grants = { ...grants, sandbox: { available: true, state: "ready", provider: "Windows", platform: "win32" } };

it("shows what a file edit changes as a diff, folding a long one", () => {
  const rows = Array.from({ length: 80 }, (_, index) => `+added ${index}`).join("\n");
  const diff = `--- a/a.py\n+++ b/a.py\n@@ -3,1 +3,80 @@\n-old line\n${rows}\n`;
  const { container } = render(<InteractionCard sessionId="s" interaction={{
    request_id: "edit", kind: "permission", tool_name: "edit", operation: "file_write", subject: "a.py", choices,
    change: { diff, additions: 80, deletions: 1, diff_truncated: false },
  }} respond={vi.fn()} />);
  expect(container.querySelector(".diff-del .diff-text")?.textContent).toBe("old line");
  expect(container.querySelector(".diff-del .diff-line-old")?.textContent).toBe("3");
  expect(container.textContent).not.toContain("added 79");
  fireEvent.click(container.querySelector(".diff-more")!);
  expect(container.textContent).toContain("added 79");
  expect(container.querySelector(".permission-preview")).toBeNull();
});

it("keeps file target and content separate, including long paths and a shortened preview", () => {
  const path = "/external/" + "long-directory/".repeat(20) + "result.txt";
  const { container } = render(<InteractionCard sessionId="s" interaction={{ request_id: "file", kind: "permission", tool_name: "write", operation: "file_write", subject: path, targets: [path, path], preview: "new file content", preview_truncated: true, choices }} respond={vi.fn()} />);
  expect(container.querySelector(".perm-target")?.textContent).toBe(path);
  expect(container.querySelector(".permission-preview pre")?.textContent).toBe("new file content");
  expect(screen.getByText("Wright wants to change a file")).toBeTruthy();
  expect(screen.getByRole("status").textContent).toContain("Approval applies to the complete content");
  expect(container.querySelector(".approval-target")?.textContent).not.toContain("$");
});

it("blocks Shell click and keyboard approval until setup is ready, then requires a new explicit approval", async () => {
  vi.spyOn(api, "grants").mockResolvedValue(grants);
  vi.spyOn(api, "sandbox").mockResolvedValue(readyGrants.sandbox!);
  const respond = vi.fn().mockResolvedValue(true);
  render(<InteractionCard sessionId="s" interaction={shellInteraction} respond={respond} />);
  const allow = screen.getByRole("button", { name: /Allow once/i }) as HTMLButtonElement;
  expect(allow.disabled).toBe(true);
  const initialize = await screen.findByRole("button", { name: "Set up Microsoft MXC" });
  fireEvent.keyDown(screen.getByRole("alert"), { key: "Enter", altKey: true });
  fireEvent.click(allow);
  expect(respond).not.toHaveBeenCalled();
  fireEvent.click(initialize);
  await waitFor(() => expect(allow.disabled).toBe(false));
  expect(api.sandbox).toHaveBeenCalledWith("s", "setup");
  expect(respond).not.toHaveBeenCalled();
  fireEvent.click(allow);
  await waitFor(() => expect(respond).toHaveBeenCalledWith("shell", "allow_once"));
});

it("can deny a Shell request even when isolation is unavailable", async () => {
  vi.spyOn(api, "grants").mockResolvedValue(grants);
  const respond = vi.fn().mockResolvedValue(true);
  render(<InteractionCard sessionId="s" interaction={shellInteraction} respond={respond} />);
  fireEvent.click(screen.getByRole("button", { name: /Deny/ }));
  await waitFor(() => expect(respond).toHaveBeenCalledWith("shell", "deny"));
});

it("network opt-in can remember sandbox network and cannot silently save offline authority", async () => {
  vi.spyOn(api, "grants").mockResolvedValue(readyGrants);
  const interaction = { ...shellInteraction, risk_flags: ["executes_shell", "network_fetch"] };
  const respond = vi.fn(() => new Promise<boolean>(() => undefined));
  render(<InteractionCard sessionId="s" interaction={interaction} respond={respond} />);
  await waitFor(() => expect((screen.getByRole("button", { name: /Allow once/i }) as HTMLButtonElement).disabled).toBe(false));
  expect(screen.getByRole("button", { name: /Allow “echo hello” for this session/ })).toBeTruthy();
  fireEvent.click(screen.getByRole("checkbox"));
  expect(screen.getByRole("button", { name: /Allow sandbox network for this session/ })).toBeTruthy();
  expect(screen.queryByRole("button", { name: /Allow “echo hello” for this session/ })).toBeNull();
  fireEvent.click(screen.getByText("More options"));
  expect(screen.getByText(/Offline command rules cannot be saved while network is selected/)).toBeTruthy();
  const save = screen.getByRole("button", { name: "Save and allow" }) as HTMLButtonElement;
  expect(save.disabled).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: /Allow once with network/i }));
  await waitFor(() => expect(respond).toHaveBeenCalledWith("shell", "allow_once_network"));
});

it("saves sandbox network from the session button while network is selected", async () => {
  vi.spyOn(api, "grants").mockResolvedValue(readyGrants);
  const interaction = { ...shellInteraction, risk_flags: ["executes_shell", "network_fetch"] };
  const respond = vi.fn().mockResolvedValue(true);
  render(<InteractionCard sessionId="s" interaction={interaction} respond={respond} />);
  await waitFor(() => expect((screen.getByRole("button", { name: /Allow once/i }) as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(screen.getByRole("button", { name: /Allow sandbox network for this session/ }));
  await waitFor(() => expect(respond).toHaveBeenCalledWith("shell", "allow_session_sandbox_network"));
});

it("keeps the network option under More options for a command that does not look networked", async () => {
  vi.spyOn(api, "grants").mockResolvedValue(readyGrants);
  render(<InteractionCard sessionId="s" interaction={shellInteraction} respond={vi.fn()} />);
  await waitFor(() => expect((screen.getByRole("button", { name: /Allow once/i }) as HTMLButtonElement).disabled).toBe(false));
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(screen.queryByText(/recorded in the session log/)).toBeNull();
  fireEvent.click(screen.getByText("More options"));
  expect(screen.getByRole("checkbox", { name: /network/i })).toBeTruthy();
  const options = [...document.querySelectorAll(".approval-option")].map((row) => row.textContent ?? "");
  expect(options.at(-1)).toMatch(/Sandbox network/);
});

it("shows only the facts that change the decision, localized", async () => {
  setLocale("zh-CN");
  vi.spyOn(api, "grants").mockResolvedValue(readyGrants);
  const { rerender, container } = render(<InteractionCard sessionId="s" interaction={shellInteraction} respond={vi.fn()} />);
  // "Runs a shell command" is already said by the title; no badge repeats it.
  expect(container.querySelectorAll(".approval-badge")).toHaveLength(0);
  rerender(<InteractionCard sessionId="s" interaction={{ ...shellInteraction, risk_level: "elevated", risk_flags: ["executes_shell", "deletes_files"] }} respond={vi.fn()} />);
  expect(screen.getByText("删除文件")).toBeTruthy();
  expect(container.querySelector(".approval-card.elevated")).toBeTruthy();
});

it("names the folders a sandboxed command may change in words", () => {
  render(<InteractionCard sessionId="s" root="/project" respond={vi.fn()} interaction={{
    request_id: "r", kind: "permission", tool_name: "shell", operation: "shell", command: "ls", targets: ["ls"],
    execution_mode: "sandbox", sandbox_reads_openly: true, choices,
    sandbox_writable: ["/project", "/private/var/folders/x/T/wright-501/sessions/c8eec81068ac", "/data"],
  }} />);
  expect(screen.getByText(/can write to this project, its temporary folder, \/data$/)).toBeTruthy();
});

it("does not approve while the user is using a scope selector", () => {
  const respond = vi.fn();
  render(<InteractionCard sessionId="s" interaction={{ request_id: "file", kind: "permission", choices }} respond={respond} />);
  fireEvent.click(screen.getByText("More options"));
  fireEvent.keyDown(screen.getAllByRole("radio")[0], { key: "Enter", altKey: true });
  expect(respond).not.toHaveBeenCalled();
});

it("ignores a previous session's delayed readiness when switching sessions", async () => {
  let finish: (value: Grants) => void = () => undefined;
  vi.spyOn(api, "grants").mockImplementation((sessionId) => sessionId === "old" ? new Promise((resolve) => { finish = resolve; }) : Promise.resolve(grants));
  const respond = vi.fn();
  const { rerender } = render(<InteractionCard sessionId="old" interaction={shellInteraction} respond={respond} />);
  rerender(<InteractionCard sessionId="new" interaction={shellInteraction} respond={respond} />);
  await screen.findByRole("button", { name: "Set up Microsoft MXC" });
  finish(readyGrants);
  await waitFor(() => expect((screen.getByRole("button", { name: /Allow once/i }) as HTMLButtonElement).disabled).toBe(true));
  fireEvent.keyDown(screen.getByRole("alert"), { key: "Enter", altKey: true });
  expect(respond).not.toHaveBeenCalled();
});

const executableChoice = {
  id: "allow_session_command_executable", label: "Session", scope: "/usr/bin/python *", persistence: "Session",
  lifetime: "session", resource_kind: "command", operations: ["shell"],
  resource: { kind: "command", command_match: "executable", argv: ["/usr/bin/python"], cwd: "/project", sandbox_key: "offline", dialect: "posix" },
};

it("makes arbitrary interpreter arguments and subprocesses explicit before quick approval", async () => {
  vi.spyOn(api, "grants").mockResolvedValue(readyGrants);
  const respond = vi.fn().mockResolvedValue(true);
  render(<InteractionCard sessionId="s" root="/project" interaction={{ ...shellInteraction, command: "python -c 'print(1)'", choices: [...shellInteraction.choices!, executableChoice] }} respond={respond} />);
  expect(screen.getByText(/Includes running interpreter code and scripts/).textContent).toContain("launch subprocesses");
  expect(screen.getByText(/Offline and limited by the OS sandbox/)).toBeTruthy();
  const button = screen.getByRole("button", { name: /Allow any arguments for python.*for this session/ });
  await waitFor(() => expect(button).toHaveProperty("disabled", false));
  fireEvent.click(button);
  await waitFor(() => expect(respond).toHaveBeenCalledWith("shell", executableChoice.id));
});

it("defaults to the session rule, preserving exact commands and explicit long-term choices", async () => {
  vi.spyOn(api, "grants").mockResolvedValue(readyGrants);
  const respond = vi.fn().mockResolvedValue(true);
  const project = { ...executableChoice, id: "allow_project_command_executable", lifetime: "project" };
  render(<InteractionCard sessionId="s" interaction={{ ...shellInteraction, choices: [...shellInteraction.choices!, executableChoice, project] }} respond={respond} />);
  fireEvent.click(screen.getByText("More options"));
  expect(screen.getByLabelText(/Any arguments for python · for this session/)).toHaveProperty("checked", true);
  expect(screen.getByLabelText(/Any arguments for python · in this project/)).toHaveProperty("checked", false);
  const exact = screen.getByLabelText(/“echo hello” for this session/);
  fireEvent.click(exact);
  await waitFor(() => expect(screen.getByRole("button", { name: "Save and allow" })).toHaveProperty("disabled", false));
  fireEvent.click(screen.getByRole("button", { name: "Save and allow" }));
  await waitFor(() => expect(respond).toHaveBeenCalledWith("shell", "allow_session_rule"));
});

it("recommends a bounded argument prefix when offered without hiding the executable option", () => {
  const prefix = { ...executableChoice, id: "prefix", resource: { ...executableChoice.resource, argv: ["/usr/bin/git", "status"], command_match: "argv_prefix" } };
  expect(quickChoice([executableChoice, prefix], false)?.id).toBe("prefix");
  expect(describeChoice(prefix)).toContain("any following arguments for git status");
  expect(describeChoice(executableChoice)).toContain("any arguments for python");
});

it("distinguishes HTTP origin from exact path and recommends all paths with the current method", async () => {
  const respond = vi.fn().mockResolvedValue(true);
  const origin = { id: "allow_session_rule", label: "Session", scope: "GET https://example.com:443", persistence: "", lifetime: "session", resource_kind: "network", operations: ["network_read"], resource: { kind: "network", scheme: "https", host: "example.com", port: 443, methods: ["GET"], path_match: "origin" } };
  const path = { ...origin, id: "allow_session_network_path", scope: "GET https://example.com:443/api", resource: { ...origin.resource, path_match: "exact", path: "/api" } };
  render(<InteractionCard sessionId="s" interaction={{ request_id: "http", kind: "permission", tool_name: "http_request", http_method: "GET", http_target: "https://example.com/api", choices: [{ id: "allow_once", label: "Once", scope: "", persistence: "" }, path, origin] }} respond={respond} />);
  expect(screen.getByRole("button", { name: /Allow GET requests to all paths at https:\/\/example.com:443/ })).toBeTruthy();
  fireEvent.click(screen.getByText("More options"));
  fireEvent.click(screen.getByLabelText(/GET requests to the exact path https:\/\/example.com:443\/api/));
  fireEvent.click(screen.getByRole("button", { name: "Save and allow" }));
  await waitFor(() => expect(respond).toHaveBeenCalledWith("http", path.id));
});

it("renders and revokes command, HTTP path and named tool records using server identity", async () => {
  vi.spyOn(api, "revokeGrant").mockResolvedValue({ ...readyGrants, grants: [] });
  const records: Grants = { ...readyGrants, grants: [
    { id: "python-id", source: "project", lifetime: "project", resource_kind: "command", target: "/usr/bin/python", operations: ["shell"], recursive: false, cwd: "/project", resource: executableChoice.resource },
    { id: "http-id", source: "session", lifetime: "session", resource_kind: "network", target: "https://example.com/api", http_methods: ["GET"], operations: ["network_read"], recursive: false, resource: { path_match: "exact", methods: ["GET"] } },
    { id: "search-id", source: "user", lifetime: "user", resource_kind: "tool", target: "web_search", tool: "web_search", operations: ["network_read"], recursive: false },
  ] };
  render(<PermissionGrants sessionId="s" grants={records} update={vi.fn()} />);
  // Rules read as short patterns, programs named rather than pathed; the full rule and its caveat stay one hover away.
  const rows = [...document.querySelectorAll(".rule-row")];
  expect(rows.map((row) => row.querySelector(".rule-row-pattern")?.textContent)).toEqual(["GET https://example.com/api", "python *", "web_search"]);
  expect(rows.map((row) => row.querySelector("small")?.textContent)).toEqual(["This session", "This project", "All projects · Network read"]);
  expect(rows[1].getAttribute("title")).toContain("any arguments for /usr/bin/python");
  expect(rows[1].getAttribute("title")).toContain(commandRuleDetails(executableChoice.resource));
  expect(rows[0].getAttribute("title")).toBe("GET requests to the exact path https://example.com/api (any query parameters)");
  expect(rows[2].getAttribute("title")).toContain("Applies to every project on this device.");
  expect(rows.every((row) => row.querySelector(".rule-row-effect")?.textContent === "Allow")).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Revoke authorization for /usr/bin/python" }));
  await waitFor(() => expect(api.revokeGrant).toHaveBeenCalledWith("s", "python-id", "project", "revision-a"));
});

it("localizes broad program, HTTP path and recursive directory scope in Chinese", () => {
  setLocale("zh-CN");
  expect(describeChoice(executableChoice)).toContain("任意参数运行 python");
  expect(describeGrant({ id: "http", source: "session", lifetime: "session", resource_kind: "network", target: "https://example.com/api", operations: ["network_read"], recursive: false, resource: { path_match: "exact", methods: ["GET"] } })).toBe("仅对路径 https://example.com/api 的 GET 请求（查询参数不限）");
  render(<InteractionCard sessionId="s" interaction={{ request_id: "file", kind: "permission", choices }} respond={vi.fn()} />);
  fireEvent.click(screen.getByText("更多选项"));
  expect(screen.getByText("包括此目录和所有子目录中的全部文件。")).toBeTruthy();
});

it("toggles session sandbox network from the permission status card", async () => {
  const update = vi.fn();
  const empty = { ...readyGrants, grants: [] };
  vi.spyOn(api, "addGrant").mockResolvedValue({ ...empty, grants: [{ id: "net", source: "session", lifetime: "session", resource_kind: "sandbox_network", target: "sandbox network", operations: ["network_read", "network_write"], recursive: false }] });
  render(<PermissionsPanel sessionId="s" grants={empty} update={update} interactionMode="agent" permissionMode="bypass" />);
  const toggle = screen.getByRole("switch", { name: "Network access" });
  expect(toggle.getAttribute("aria-checked")).toBe("false");
  expect(toggle.closest(".pm-row")?.textContent).toContain("Asks first");
  fireEvent.click(toggle);
  await waitFor(() => expect(api.addGrant).toHaveBeenCalledWith("s", { kind: "sandbox_network" }, "session", empty.version));
});

it("explains the network switch on the status row tooltip instead of cluttering the panel", () => {
  const empty = { ...readyGrants, grants: [] };
  render(<PermissionsPanel sessionId="s" grants={empty} update={vi.fn()} interactionMode="agent" permissionMode="default" />);
  const row = screen.getByText("Network access").closest(".pm-row");
  expect(row?.getAttribute("title")).toMatch(/Needed for installing packages/);
  expect(screen.queryByText(/Needed for installing packages/)).toBeNull();
  expect(screen.queryByRole("button", { name: "Also allow sandbox network for this session" })).toBeNull();
});

it("on host includes network with the shell and still asks before commands", () => {
  const shell = {
    operation: "shell" as const,
    defaults: {
      in_scope: { decision: "ask" as const, source: "", reason_code: "", reason_params: {} },
      outside_scope: { decision: "ask" as const, source: "", reason_code: "", reason_params: {} },
    },
    directories: [], read_only: [] as string[], rules: [], constraints: [] as string[], precedence: [] as string[],
  };
  render(<PermissionsPanel sessionId="s" grants={{ ...readyGrants, grants: [], execution_mode: "host", effective_policy: [shell] }} update={vi.fn()} interactionMode="agent" permissionMode="bypass" executionMode="host" />);
  expect(screen.getByText("Run commands in this project").closest("li")?.textContent).toMatch(/Asks first/);
  const network = screen.getByText("Network access").closest(".pm-row")!;
  expect(network.textContent).toMatch(/Automatic/);
  expect(screen.getByText("Host Shell has network access")).toBeTruthy();
  expect(screen.queryByRole("switch", { name: "Network access" })).toBeNull();
});

it("revokes a session sandbox network grant from the status card", async () => {
  const update = vi.fn();
  const granted: Grants = { ...readyGrants, grants: [{ id: "net", source: "session", lifetime: "session", resource_kind: "sandbox_network", target: "sandbox network", operations: ["network_read", "network_write"], recursive: false }] };
  vi.spyOn(api, "revokeGrant").mockResolvedValue({ ...readyGrants, grants: [] });
  render(<PermissionsPanel sessionId="s" grants={granted} update={update} interactionMode="agent" permissionMode="bypass" />);
  expect(screen.getByText("Sandbox commands may use the network")).toBeTruthy();
  expect(screen.getByRole("switch", { name: "Network access" }).getAttribute("aria-checked")).toBe("true");
  fireEvent.click(screen.getByRole("switch", { name: "Network access" }));
  await waitFor(() => expect(api.revokeGrant).toHaveBeenCalledWith("s", "net", "session", granted.version));
});

it("describes a sandbox network grant", () => {
  expect(describeGrant({ id: "net", source: "session", lifetime: "session", resource_kind: "sandbox_network", target: "sandbox network", operations: ["network_read", "network_write"], recursive: false })).toBe("Sandbox commands may use the network");
  expect(describeChoice({ id: "allow_session_sandbox_network", label: "Session", scope: "Sandbox network", persistence: "", lifetime: "session", resource_kind: "sandbox_network" })).toContain("sandbox network for this session");
});

it("names program rules by program and keeps the interpreter caveat for interpreters", () => {
  const rule = (id: string, path: string) => ({ id, source: "project", lifetime: "project" as const, resource_kind: "command", target: path, operations: ["shell"], recursive: false, resource: { ...executableChoice.resource, argv: [path] } });
  render(<PermissionGrants sessionId="s" grants={{ ...readyGrants, grants: [rule("a", "/opt/homebrew/bin/python3"), rule("b", "/usr/bin/tail")] }} update={vi.fn()} />);
  expect(screen.getByText("python3 *")).toBeTruthy();
  expect(screen.getByText("tail *")).toBeTruthy();
  // Only a program that runs code it is given carries the interpreter caveat.
  const [python, tail] = [...document.querySelectorAll(".rule-row")].map((row) => row.getAttribute("title") ?? "");
  expect(python).toContain(commandRuleDetails(executableChoice.resource));
  expect(tail).not.toContain(commandRuleDetails(executableChoice.resource));
});

it("lists saved grants, then the policy's ask and deny rules once each, and lets user and project restrictions be removed", async () => {
  const policy = (operation: "file_read" | "file_write" | "shell", rules: EffectivePolicy["rules"]): EffectivePolicy => ({
    operation, defaults: { in_scope: { decision: "allow", source: "", reason_code: "", reason_params: {} }, outside_scope: { decision: "ask", source: "", reason_code: "", reason_params: {} } },
    directories: [], read_only: [], rules, constraints: [], precedence: [],
  });
  const deny = { effect: "deny" as const, scope: "user" as const, rule: { id: "deny-rm" }, target: "rm *", resource_kind: "command", operations: ["shell"], tool: "shell", description: "never delete", conditional: true };
  const ask = { ...deny, effect: "ask" as const, scope: "project" as const, rule: { id: "ask-push" }, target: "git push*", description: "", conditional: false };
  const allow = { ...deny, effect: "allow" as const, target: "/project/a" };
  const update = vi.fn();
  vi.spyOn(api, "revokeGrant").mockResolvedValue({ ...readyGrants, grants: [] });
  render(<PermissionsPanel sessionId="s" grants={{ ...readyGrants, effective_policy: [policy("shell", [deny, ask, allow]), policy("file_write", [deny])] }} update={update} interactionMode="agent" permissionMode="default" />);
  const rows = [...document.querySelectorAll(".rule-row")];
  expect(rows.map((row) => [row.querySelector(".rule-row-pattern")?.textContent, row.querySelector(".rule-row-effect")?.textContent])).toEqual([["/project/a", "Allow"], ["git push*", "Ask"], ["rm *", "Block"]]);
  expect(rows[2].querySelector("small")?.textContent).toBe("All projects · Conditional rule");
  expect(rows[2].getAttribute("title")).toBe("never delete");
  expect(rows.map((row) => Boolean(row.querySelector(".rule-row-revoke")))).toEqual([true, true, true]);
  expect(document.querySelector(".permission-manager .section-count")?.textContent).toBe("3");
  fireEvent.click(rows[1].querySelector(".rule-row-revoke")!);
  await waitFor(() => expect(api.revokeGrant).toHaveBeenCalledWith("s", "ask-push", "project", "revision-a"));
});

it("does not let built-in deny rules be removed", () => {
  const policy = (operation: "file_read" | "file_write" | "shell", rules: EffectivePolicy["rules"]): EffectivePolicy => ({
    operation, defaults: { in_scope: { decision: "allow", source: "", reason_code: "", reason_params: {} }, outside_scope: { decision: "ask", source: "", reason_code: "", reason_params: {} } },
    directories: [], read_only: [], rules, constraints: [], precedence: [],
  });
  const deny = { effect: "deny" as const, scope: "user" as const, rule: { id: "deny-root", source: "builtin" }, target: "rm -* /", resource_kind: "command", operations: ["shell"], tool: "shell", description: "", conditional: true, locked: true };
  render(<PermissionsPanel sessionId="s" grants={{ ...readyGrants, grants: [], effective_policy: [policy("shell", [deny])] }} update={vi.fn()} interactionMode="agent" permissionMode="default" />);
  const row = document.querySelector(".rule-row")!;
  expect(row.querySelector(".rule-row-pattern")?.textContent).toBe("rm -* /");
  expect(row.querySelector("small")?.textContent).toBe("Built-in");
  expect(row.querySelector(".rule-row-revoke")).toBeNull();
});

it("puts the shell location on its own line under the label", () => {
  render(<PermissionsPanel sessionId="s" grants={{ ...readyGrants, grants: [], execution_mode: "host" }} update={vi.fn()} interactionMode="agent" permissionMode="default" executionMode="host" />);
  const row = screen.getByText("Run commands in this project").closest("li")!;
  expect(row.querySelector(".glance-label")?.textContent).toBe("Run commands in this project");
  expect(row.querySelector(".glance-note")?.textContent).toBe("Host (no sandbox)");
});

it("asks about a host a running command connects to and offers a session host rule", async () => {
  const respond = vi.fn().mockResolvedValue(true);
  render(<InteractionCard sessionId="s" interaction={{
    request_id: "call:egress:1", kind: "permission", tool_name: "shell", operation: "network_connect",
    subject: "pypi.org:443", command: "pip install requests", cwd: "/project", risk_flags: [],
    reason_code: "permission.network_host_unknown", reason_params: { host: "pypi.org", port: "443" },
    choices: [
      { id: "allow_once", label: "Allow for this command", scope: "pypi.org:443", persistence: "" },
      { id: "allow_session_network_host", label: "Session", scope: "network pypi.org:443", persistence: "", lifetime: "session", resource_kind: "network_host", operations: ["network_read", "network_write"], resource: { kind: "network", tool_name: "*", host: "pypi.org", port: 443 } },
      { id: "deny", label: "Deny", scope: "", persistence: "" },
    ],
  }} respond={respond} />);
  expect(screen.getByText("A running command wants to reach a host")).toBeTruthy();
  expect(document.querySelector(".perm-target")?.textContent).toBe("pypi.org:443");
  expect(screen.getByText("From: pip install requests")).toBeTruthy();
  expect(screen.getByRole("button", { name: /Allow for this command/ })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /Allow pypi.org:443 for this session/ }));
  await waitFor(() => expect(respond).toHaveBeenCalledWith("call:egress:1", "allow_session_network_host"));
});

it("labels saved host rules as covering every network tool", () => {
  const row = { id: "h", source: "session", lifetime: "session", resource_kind: "network", target: "pypi.org:443", operations: ["network_read", "network_write"], recursive: false, tool: "*",
    resource: { kind: "network", tool_name: "*", host: "pypi.org", port: 443, methods: [], host_match: "exact", allow_private: false } };
  expect(describeGrant(row)).toContain("Network host pypi.org:443");
  expect(describeGrant(row)).not.toContain("GET");
});

it("scopes Session rules to session and project while counting global and built-in rules on the Settings link", () => {
  const policy = (rules: EffectivePolicy["rules"]): EffectivePolicy => ({
    operation: "shell",
    defaults: { in_scope: { decision: "ask", source: "", reason_code: "", reason_params: {} }, outside_scope: { decision: "ask", source: "", reason_code: "", reason_params: {} } },
    directories: [], read_only: [], rules, constraints: [], precedence: [],
  });
  const onOpen = vi.fn();
  const scoped: Grants = {
    ...readyGrants,
    grants: [
      { id: "g-session", source: "session", lifetime: "session", resource_kind: "file", target: "/project/s.ts", operations: ["file_read"], recursive: false },
      { id: "g-project", source: "project", lifetime: "project", resource_kind: "file", target: "/project/p.ts", operations: ["file_read"], recursive: false },
      { id: "g-user", source: "user", lifetime: "user", resource_kind: "tool", target: "web_search", tool: "web_search", operations: ["network_read"], recursive: false },
    ],
    effective_policy: [policy([
      { effect: "ask", scope: "project", rule: { id: "ask-p" }, target: "npm publish*", resource_kind: "command", operations: ["shell"], tool: "shell", description: "", conditional: false },
      { effect: "ask", scope: "user", rule: { id: "ask-u" }, target: "sudo *", resource_kind: "command", operations: ["shell"], tool: "shell", description: "", conditional: true },
      { effect: "deny", scope: "user", rule: { id: "b1", source: "builtin" }, target: "rm -* /", resource_kind: "command", operations: ["shell"], tool: "shell", description: "", conditional: true, locked: true },
      { effect: "deny", scope: "user", rule: { id: "b2", source: "builtin" }, target: "rm -* ~", resource_kind: "command", operations: ["shell"], tool: "shell", description: "", conditional: true, locked: true },
    ])],
  };
  render(<PermissionsPanel sessionId="s" grants={scoped} update={vi.fn()} interactionMode="agent" permissionMode="default" onPermissionSettings={onOpen} />);
  const patterns = [...document.querySelectorAll(".rule-row-pattern")].map((el) => el.textContent);
  expect(patterns).toEqual(["/project/s.ts", "/project/p.ts", "npm publish*"]);
  const link = screen.getByRole("button", { name: "Global rules (4)" });
  fireEvent.click(link);
  expect(onOpen).toHaveBeenCalledTimes(1);
});

it("hides ready macOS sandbox cards, shows unready sandbox cards, and collapses effective policy by default", () => {
  const macReady: Grants = { ...readyGrants, grants: [], sandbox: { available: true, state: "ready", provider: "Seatbelt", platform: "darwin" } };
  const { rerender } = render(<PermissionsPanel sessionId="s" grants={macReady} update={vi.fn()} interactionMode="agent" permissionMode="default" />);
  expect(document.querySelector(".sandbox-card")).toBeNull();
  expect(screen.getByRole("radio", { name: "Sandbox (default)" }).getAttribute("title")).toContain("Seatbelt");
  const fold = document.querySelector("details.perm-effective-fold") as HTMLDetailsElement | null;
  expect(fold).toBeTruthy();
  expect(fold?.open).toBe(false);

  const winFailed: Grants = { ...readyGrants, grants: [], sandbox: { available: false, state: "failed", provider: "Windows", platform: "win32" } };
  rerender(<PermissionsPanel sessionId="s" grants={winFailed} update={vi.fn()} interactionMode="agent" permissionMode="default" />);
  expect(document.querySelector(".pm-notices .sandbox-card")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Set up Microsoft MXC" })).toBeTruthy();
});

it("labels every risk flag the runtime sends instead of showing raw keys", () => {
  const flags = [
    "controls_live_execution", "external_mcp", "memory_egress", "network_read", "persistent_automation",
    "persistent_state", "private_network", "starts_agent_execution",
  ];
  for (const locale of ["en", "zh-CN"] as const) {
    setLocale(locale);
    render(<InteractionCard sessionId="s" root="/project" interaction={{
      request_id: "r", kind: "permission", tool_name: "memory_write", operation: "memory_write", targets: ["fact"],
      risk_flags: flags, choices,
    }} respond={vi.fn()} />);
    expect(screen.queryAllByText(/web\.risk_flag\./)).toHaveLength(0);
    cleanup();
  }
});

it("says which remembered detail a push would send, beside the real command", () => {
  setLocale("en");
  render(<InteractionCard sessionId="s" root="/project" interaction={{
    request_id: "r", kind: "permission", tool_name: "shell", subject: "git push origin main", command: "git push origin main",
    operation: "shell", risk_flags: ["memory_egress"], choices, reason: "fallback", reason_code: "permission.needs_approval",
    private_memory: { code: "permission.memory_egress", params: { found: "“alex@example.com”" } },
  }} respond={vi.fn()} />);
  expect(screen.getByText("git push origin main")).toBeTruthy();
  expect(screen.getByText("This would send private information Wright remembers: “alex@example.com”")).toBeTruthy();
  expect(screen.queryByText("Contains personal information from memory")).toBeNull();
});

it("names the subagent that asks, falling back to its id", () => {
  const ask = { request_id: "r", kind: "permission" as const, tool_name: "shell", agent_task_id: "task-1", agent_depth: 1,
    choices: [{ id: "allow_once", label: "Once", scope: "", persistence: "" }] };
  const index = new Map([["task-1", { task_id: "task-1", parent_id: "", tool_call_id: "c", depth: 1, status: "running",
    task: "Run the backend tests", title: "", steps: 0, step_budget: 20, started_at: null, ended_at: null, total_tokens: 0, cost_usd: null,
    prompt_tokens: null, cache_read_tokens: null, error: "", result: "",
    rounds: 1, worktree: "", changed_files: [], content: "", tools: [], live: true }]]);
  const { unmount } = render(<SubagentContext.Provider value={{ index, scope: null }}>
    <InteractionCard sessionId="s" interaction={ask} respond={vi.fn()} />
  </SubagentContext.Provider>);
  expect(screen.getByText("Asked by a subagent: Run the backend tests")).toBeTruthy();
  unmount();
  render(<InteractionCard sessionId="s" interaction={ask} respond={vi.fn()} />);
  expect(screen.getByText("Subagent task-1")).toBeTruthy();
  cleanup();
  render(<InteractionCard sessionId="s" interaction={{ ...ask, agent_task_id: undefined }} respond={vi.fn()} />);
  expect(document.querySelector(".approval-origin")).toBeNull();
});

it("names the subagent an approval would start, keeping the full task to read", () => {
  const ask = { request_id: "uuid", kind: "permission" as const, tool_name: "spawn_agent", subject: "Long task text.",
    risk_flags: ["starts_agent_execution"], choices: [{ id: "allow_once", label: "Once", scope: "", persistence: "" }] };
  render(<SubagentContext.Provider value={{ index: new Map(), scope: null, taskTitles: new Map([["Long task text.", "Map routes"]]) }}>
    <InteractionCard sessionId="s" interaction={ask} respond={vi.fn()} />
  </SubagentContext.Provider>);
  expect(screen.getByRole("heading", { name: "Wright wants to start a subagent" })).toBeTruthy();
  expect(screen.getByText("Map routes")).toBeTruthy();
  expect(document.querySelector(".perm-target")?.textContent).toBe("Long task text.");
});

it("lists every subagent of a batch and answers for all of them at once", async () => {
  const respond = vi.fn().mockResolvedValue(true);
  const tasks = ["Map the routes", "Read the tests"];
  const ask = { request_id: "uuid", kind: "permission" as const, tool_name: "spawn_agent", subject: tasks[0],
    risk_flags: ["starts_agent_execution"], choices: [
      { id: "allow_once", label: "Once", scope: "", persistence: "" },
      { id: "allow_once_batch", label: "Allow all 2", scope: "", persistence: "", resource: { tasks } },
      { id: "deny", label: "Deny", scope: "", persistence: "" }] };
  render(<InteractionCard sessionId="s" interaction={ask} respond={respond} />);
  expect(screen.getByRole("heading", { name: "Wright wants to start 2 subagents" })).toBeTruthy();
  expect([...document.querySelectorAll(".approval-tasks li")].map((item) => item.textContent)).toEqual(tasks);
  expect(screen.queryByText("More options")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /Allow all 2/ }));
  await waitFor(() => expect(respond).toHaveBeenCalledWith("uuid", "allow_once_batch"));
});

it("lists what the command line allows without offering to revoke it", () => {
  const added = { ...grants.grants[0], id: "added", source: "run", lifetime: "run", resource_kind: "directory", target: "/library" };
  render(<PermissionGrants sessionId="s" grants={{ ...grants, grants: [added, ...grants.grants] }} update={() => undefined}
    onOpenGlobalRules={() => undefined} />);
  expect(screen.getByText(/Until Wright exits/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /Revoke.*\/library/ })).toBeNull();
  expect(screen.getByRole("button", { name: /Revoke.*\/project\/a/ })).toBeTruthy();
});
