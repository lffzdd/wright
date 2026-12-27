import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { UserMessage } from "../cards/Messages";
import { emptyDraft, hasDraftContent, withQuote } from "../composer/draft";
import { sentText } from "../session/sentText";
import { findQuoted, revealQuoted } from "./findQuote";
import { QuotePopover } from "./QuotePopover";
import { RevealQuoteContext } from "./quoteContext";
import { makeQuote, splitQuotes, withQuotes, type Quote } from "./quotes";

const quotes: Quote[] = [{ from: "main", text: "one\n\n  two" }, { from: "side", text: "> three" }];

beforeEach(() => { Element.prototype.scrollIntoView = vi.fn(); });
afterEach(() => { cleanup(); document.body.innerHTML = ""; });

describe("quotes in a message", () => {
  it("come back out of what was sent, and leave the person's own quote lines alone", () => {
    const sent = withQuotes("> mine\nwhy?", quotes);
    expect(sent.startsWith("> [main conversation]\n> one\n>\n>   two\n\n> [side conversation]\n> > three")).toBe(true);
    expect(splitQuotes(sent)).toEqual({ quotes, text: "> mine\nwhy?" });
    expect(splitQuotes("> mine\nwhy?")).toEqual({ quotes: [], text: "> mine\nwhy?" });
  });

  it("stand after a command, which has to come first", () => {
    const sent = withQuotes("/review this", quotes);
    expect(sent.startsWith("/review this\n\n> [main")).toBe(true);
    expect(splitQuotes(sent)).toEqual({ quotes, text: "/review this" });
  });

  it("are enough to send, are kept once, and a queued message names its own words", () => {
    const once = withQuote(emptyDraft(), quotes[0]);
    expect(hasDraftContent(once)).toBe(true);
    expect(withQuote(once, { ...quotes[0] })).toBe(once);
    expect(makeQuote("main", " \n ")).toBeNull();
    expect(sentText(withQuotes("why?", quotes))).toBe("why?");
  });

  it("show above the words and lead to where they stand", () => {
    const reveal = vi.fn();
    render(<RevealQuoteContext.Provider value={reveal}>
      <UserMessage text={withQuotes("why?", [quotes[0]])} />
    </RevealQuoteContext.Provider>);
    expect(screen.getByText("why?")).toBeTruthy();
    expect(screen.queryByText(/main conversation/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /one/ }));
    expect(reveal).toHaveBeenCalledWith(quotes[0]);
  });
});

describe("finding quoted text", () => {
  it("looks past line breaks and markup, and not at messages that quote it", () => {
    document.body.innerHTML = `<div data-quote-scope="main"><button class="sent-quote">change the total here</button>
      <p id="a">Other</p><p id="b">Please <b>change</b> the
      <code>total</code> here</p></div>`;
    const scope = document.querySelector<HTMLElement>("[data-quote-scope]")!;
    expect(findQuoted(scope, "change the total\nhere")?.id).toBe("b");
    expect(findQuoted(scope, "- Please **change** the [`total`](src/a.ts) here")?.id).toBe("b");
    expect(findQuoted(scope, "nothing like it")).toBeNull();
    expect(revealQuoted({ from: "main", text: "the total" })).toBe(true);
    expect(document.getElementById("b")?.dataset.reveal).toBe("on");
    expect(revealQuoted({ from: "side", text: "the total" })).toBe(false);
  });
});

describe("the buttons over a selection", () => {
  const select = async (start: Node, end: Node) => {
    Range.prototype.getBoundingClientRect = () => new DOMRect(10, 100, 50, 20);
    window.getSelection()!.setBaseAndExtent(start, 0, end, end.textContent!.length);
    await act(async () => {
      fireEvent.pointerUp(document.body);
      await new Promise((resolve) => { setTimeout(resolve, 5); });
    });
  };

  it("quote here or in the other conversation, and only text of one conversation", async () => {
    const onQuote = vi.fn();
    render(<><div data-quote-scope="main"><p>in main</p></div><div data-quote-scope="side"><p>in side</p></div>
      <p>elsewhere</p><QuotePopover onQuote={onQuote} /></>);
    const [main, side, other] = ["in main", "in side", "elsewhere"].map((text) => screen.getByText(text).firstChild!);
    await select(other, other);
    expect(screen.queryByRole("toolbar")).toBeNull();
    await select(main, side);
    expect(screen.queryByRole("toolbar")).toBeNull();
    await select(main, main);
    fireEvent.click(screen.getByRole("button", { name: "Ask in side chat" }));
    expect(onQuote).toHaveBeenLastCalledWith({ from: "main", text: "in main" }, "side");
    expect(screen.queryByRole("toolbar")).toBeNull();
    await select(side, side);
    fireEvent.click(screen.getByRole("button", { name: "Quote in main chat" }));
    expect(onQuote).toHaveBeenLastCalledWith({ from: "side", text: "in side" }, "main");
  });
});
