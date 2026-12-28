import { describe, expect, it } from "vitest";
import { actionOf, describeChoice, mayNeedNetwork, quickRuleDetails, targetOf, type Choice } from "./approvalChoices";

const program = (path: string): Choice => ({
  id: "allow_session_command_executable", label: `any arguments for ${path}`, scope: `${path} *`, persistence: "Session",
  lifetime: "session", resource_kind: "command", operations: ["shell"],
  resource: { kind: "command", command_match: "executable", argv: [path], cwd: "/p", sandbox_key: "offline", dialect: "posix" },
});

describe("approval choices", () => {
  it("names a program rule by the program, not its full path", () => {
    expect(describeChoice(program("/usr/bin/wc"))).toBe("any arguments for wc · for this session");
  });

  it("tells one tool of an MCP server from all of them", () => {
    const tool = (name: string): Choice => ({
      id: "x", label: "", scope: name, persistence: "", lifetime: "session", resource_kind: "tool", resource: { kind: "tool", tool_name: name },
    });
    expect(describeChoice(tool("mcp__github__get_issue"))).toBe("Use mcp__github__get_issue for this session");
    expect(describeChoice(tool("mcp__github__*"))).toBe("Use every tool of github for this session");
  });

  it("warns that any arguments means any code only for programs that run code", () => {
    expect(quickRuleDetails(program("/usr/bin/wc"), false)).toBe("Offline and limited by the OS sandbox.");
    expect(quickRuleDetails(program("/usr/bin/python3.12"), false)).toMatch(/^Includes running interpreter code/);
  });

  it("puts the network option up front only for commands that look networked", () => {
    const shell = (command: string, flags: string[] = []) => ({ request_id: "r", kind: "permission" as const, command, risk_flags: flags });
    expect(mayNeedNetwork(shell("wc -l docs/release.md"))).toBe(false);
    expect(mayNeedNetwork(shell("git status && git push origin main"))).toBe(true);
    expect(mayNeedNetwork(shell("ssh host uptime"))).toBe(true);
    expect(mayNeedNetwork(shell("npm install", ["package_manager"]))).toBe(true);
    expect(mayNeedNetwork(shell("curl -s example.com", ["network_fetch"]))).toBe(true);
    expect(mayNeedNetwork(shell("ls github"))).toBe(false);
  });
});

it("does not repeat a script in the button that allows it again", () => {
  const shell = (scope: string): Choice => ({
    id: "s", label: "", scope, persistence: "", resource_kind: "shell", lifetime: "session",
  });
  expect(describeChoice(shell("npm test"))).toBe("“npm test” for this session");
  expect(describeChoice(shell("python3 - <<'PY'\nprint(1)\nPY"))).toBe("this exact command for this session");
});

it("asks about a picture with its description, and not as a request or a file change", () => {
  const drawing = {
    request_id: "r", kind: "permission" as const, tool_name: "generate_image", operation: "file_write,network_write",
    subject: "a hut", http_target: "https://images.example/v1", targets: ["https://images.example/v1", "/p/hut.png", "/p/hut.png"],
  };
  expect(actionOf(drawing)).toBe("image");
  expect(targetOf(drawing, "image")).toBe("a hut\nhttps://images.example/v1\n/p/hut.png");
});
