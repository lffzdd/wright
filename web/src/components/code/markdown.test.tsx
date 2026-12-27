import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { setLocale } from "../../i18n";
import { MarkdownContent } from "./Markdown";
import { markdownBlocks } from "./markdownBlocks";
import { FileContext, OpenFileContext } from "./openFile";

beforeEach(() => setLocale("en"));
afterEach(() => { cleanup(); setLocale("en"); });

const draw = (content: string, streaming = false) =>
  render(<MarkdownContent content={content} streaming={streaming} />).container;

it("gives a block of code in a list or a quote its buttons", () => {
  const box = draw("1. Run:\n\n   ```bash\n   npm test\n   ```\n\n2. Look\n\n> ```py\n> x = 1\n> ```");
  expect([...box.querySelectorAll(".code-lang")].map((node) => node.textContent)).toEqual(["bash", "py"]);
  expect([...box.querySelectorAll("pre")].map((node) => node.textContent)).toEqual(["npm test", "x = 1"]);
  expect(screen.getAllByRole("button", { name: "Copy code" })).toHaveLength(2);
  expect(box.querySelector("li .code-block")).toBeTruthy();
});

it("hides the marks of what is still being written, and shows them once it stays that way", () => {
  expect(draw("This is **impor", true).textContent).toBe("This is impor");
  expect(draw("See [the do", true).textContent).toBe("See the do");
  expect(draw("Run `npm t", true).querySelector("code")?.textContent).toBe("npm t");
  expect(draw("Two ** marks **left").textContent).toBe("Two ** marks **left");
});

it("ends a plain address at Chinese punctuation", () => {
  const links = (content: string) => [...draw(content).querySelectorAll("a")].map((link) => link.getAttribute("href"));
  const box = draw("打开 http://localhost:3000，然后登录");
  expect(box.querySelector("a")?.getAttribute("href")).toBe("http://localhost:3000");
  expect(box.textContent).toBe("打开 http://localhost:3000，然后登录");
  expect(links("见 www.example.com。好")).toEqual(["http://www.example.com"]);
  expect(links("[a](https://example.com/a，b) https://example.com/x?y=1"))
    .toEqual(["https://example.com/a%EF%BC%8Cb", "https://example.com/x?y=1"]);
});

it("draws the Markdown inside an element written as HTML, without what could run", () => {
  const box = draw("<details onclick=\"x()\">\n<summary>More</summary>\n\nText **bold**\n\n</details>\n\n"
    + "<script>bad()</script><a href=\"javascript:bad()\">go</a><iframe src=\"https://a.example\"></iframe>");
  expect(box.querySelector("details strong")?.textContent).toBe("bold");
  expect(box.querySelector("[onclick], script, iframe, a[href]")).toBeNull();
});

it("lists footnotes and goes to them", () => {
  const scrolled = vi.fn();
  Element.prototype.scrollIntoView = function () { scrolled(this.textContent); };
  draw("Fast[^1].\n\n[^1]: Measured twice");
  fireEvent.click(screen.getByRole("link", { name: "1" }));
  expect(scrolled.mock.calls[0][0]).toContain("Measured twice");
});

it("follows the link, not the code it is written around", () => {
  const openFile = vi.fn();
  render(<FileContext.Provider value={{ resolve: (path) => path }}><OpenFileContext.Provider value={openFile}>
    <MarkdownContent content={"[`src/a.ts`](src/a.ts#L5)"} />
  </OpenFileContext.Provider></FileContext.Provider>);
  fireEvent.click(screen.getByText("src/a.ts"));
  expect(openFile.mock.calls).toEqual([["src/a.ts", 5]]);
});

it("splits a growing text into the same blocks as the whole of it", () => {
  const text = [
    "# Title", "para\n***bold** on", "- a\n- b\n\n  more\n\n      code", "```ts\nlet a\n\nlet b\n```", "| a |\n|---|\n| 1 |",
    "1. x\n\n   ```sh\n   ls\n   ```", "Heading\n===", "> quote\nlazy", "<div>\n\nin **it**\n\n</div>", "[l][r] end", "[r]: https://e.com",
  ].join("\n\n");
  for (let end = 1; end <= text.length; end += 1) {
    const grown = markdownBlocks(text.slice(0, end));
    // A copy that nothing before it grows into.
    const fresh = markdownBlocks(`\u2028${end}\n\n${text.slice(0, end)}`).slice(1);
    expect(grown, JSON.stringify(text.slice(0, end))).toEqual(fresh);
  }
});
