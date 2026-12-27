import { afterEach, describe, expect, it } from "vitest";
import { setLocale, t } from "../../i18n";
import { localizedToolLabel, shownTool, toolLabel } from "./toolKinds";

afterEach(() => { setLocale("en"); });

describe("localizedToolLabel", () => {
  it("localizes built-in tool names in zh-CN while keeping canonical names for Settings/MCP", () => {
    setLocale("zh-CN");
    expect(localizedToolLabel("read", t)).toBe("读取");
    expect(localizedToolLabel("edit", t)).toBe("编辑");
    expect(localizedToolLabel("write", t)).toBe("写入");
    expect(localizedToolLabel("shell", t)).toBe("命令");
    expect(localizedToolLabel("update_plan", t)).toBe("更新计划");
    expect(localizedToolLabel("mcp__github__list_issues", t)).toBe("mcp__github__list_issues");
    // Canonical English names remain unchanged for Settings -> Tools and permission rules.
    expect(toolLabel("read")).toBe("Read");
    expect(shownTool("edit")).toBe("Edit");
  });

  it("matches English canonical names in en locale", () => {
    setLocale("en");
    expect(localizedToolLabel("read", t)).toBe("Read");
    expect(localizedToolLabel("edit", t)).toBe("Edit");
    expect(localizedToolLabel("shell", t)).toBe("Shell");
    expect(localizedToolLabel("update_plan", t)).toBe("UpdatePlan");
  });
});
