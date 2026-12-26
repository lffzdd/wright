import { render } from "@testing-library/react";
import { expect, it } from "vitest";
import { SentText } from "./SentText";

it.each([
  ["Look at @src/app.py and @README.md", ["@src/app.py", "@README.md"]],
  ["看看@src/app.py。", ["@src/app.py"]],
  ["Remember my email is alex.chen@example.com.", []],
  ["See https://example.com/@user/post", []],
])("marks references to files, not addresses: %s", (text, marked) => {
  const { container } = render(<SentText text={text} />);
  expect([...container.querySelectorAll(".prompt-reference")].map((node) => node.textContent)).toEqual(marked);
  expect(container.textContent).toBe(text);
});
