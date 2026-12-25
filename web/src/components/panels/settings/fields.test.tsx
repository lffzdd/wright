import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { RuntimeSetting } from "../../../types";
import { TextSetting } from "./fields";

const item = {
  key: "llm.context_limit", kind: "int", default: 0, value: 0, choices: [], scopes: ["user"],
} as unknown as RuntimeSetting;

const environment = globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean };
beforeEach(() => { environment.IS_REACT_ACT_ENVIRONMENT = false; });
afterEach(() => { environment.IS_REACT_ACT_ENVIRONMENT = true; document.body.replaceChildren(); });

it("keeps what is typed the moment the field appears", async () => {
  const apply = vi.fn();
  const host = document.body.appendChild(document.createElement("div"));
  const root = createRoot(host);
  // Type as soon as the input is in the page, before React has run the effects of that render.
  const typed = new Promise<HTMLInputElement>((resolve) => {
    new MutationObserver((_, observer) => {
      const input = host.querySelector("input");
      if (!input) return;
      observer.disconnect();
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(input, "-1");
      input.dispatchEvent(new Event("input", { bubbles: true }));
      resolve(input);
    }).observe(host, { childList: true, subtree: true });
  });
  root.render(<TextSetting item={item} label="Limit" stored={null} disabled={false} apply={apply} />);
  const input = await typed;
  await new Promise((resolve) => { setTimeout(resolve, 50); });
  expect(input.value).toBe("-1");
  input.dispatchEvent(new FocusEvent("focusout", { bubbles: true }));
  expect(apply).toHaveBeenCalledWith(-1);
  root.unmount();
});
