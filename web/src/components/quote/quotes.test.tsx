import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { UserMessage } from "../cards/Messages";
import { AttachmentChips } from "../composer/AttachmentChips";
import { emptyDraft, hasDraftContent, withQuote } from "../composer/draft";
import { sentText } from "../session/sentText";
import { findQuoted, placeOf, rowOf, searchQuoted } from "./findQuote";
import { QuotePopover } from "./QuotePopover";
import { RevealQuoteContext } from "./quoteContext";
import { makeQuote, splitQuotes, withQuotes, type Quote } from "./quotes";

const quotes: Quote[] = [{ from: "main", text: "one\n\n  two" }, { from: "side", text: "> three" }];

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

  it("can be followed from the box before they are sent, and removed one by one", () => {
    const reveal = vi.fn();
    const twice = [1, 2].map((nth) => makeQuote("main", "total", { at: "msg_1:text", nth })!);
    const draft = twice.reduce(withQuote, emptyDraft());
    expect(draft.quotes).toHaveLength(2);
    const update = vi.fn();
    render(<RevealQuoteContext.Provider value={reveal}>
      <AttachmentChips sessionId="s" draft={draft} updateDraft={update} />
    </RevealQuoteContext.Provider>);
    fireEvent.click(screen.getAllByRole("button", { name: /total/ })[1]);
    expect(reveal).toHaveBeenCalledWith(twice[1]);
    fireEvent.click(screen.getAllByRole("button", { name: /Remove/ })[0]);
    expect(update.mock.calls[0][1](draft).quotes).toEqual([twice[1]]);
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
  const scope = (html: string) => {
    document.body.innerHTML = `<div data-quote-scope="main">${html}</div>`;
    return document.querySelector<HTMLElement>("[data-quote-scope]")!;
  };
  const found = (range: Range | null) => range?.toString().replace(/\s+/g, " ");

  it("marks the words alone, past line breaks and markup, and not messages that quote them", () => {
    const page = scope(`<button class="sent-quote">change the total here</button><p>Other</p>
      <p>Please <b>change</b> the\n<code>total</code> here</p><p>and there</p>`);
    expect(found(findQuoted(page, { text: "change the total\nhere" }))).toBe("change the total here");
    expect(found(findQuoted(page, { text: "- Please **change** the [`total`](src/a.ts) here" })))
      .toBe("Please change the total here");
    expect(found(findQuoted(page, { text: "total here\nand" }))).toBe("total hereand");
    expect(findQuoted(page, { text: "nothing like it" })).toBeNull();
    expect(findQuoted(page, { text: "**" })).toBeNull();
  });

  it("finds a long quote whose middle is drawn differently, from its beginning to its end", () => {
    const words = Array.from({ length: 80 }, (_, n) => `word${n}`);
    const page = scope(`<p>${words.join(" ")}</p>`);
    const quoted = words.map((word, n) => (n === 40 ? "$x^2$" : word)).join(" ");
    expect(found(findQuoted(page, { text: quoted }))).toBe(words.join(" "));
  });

  it("remembers which reply and which time a short text was taken from", () => {
    const page = scope(`<div data-context-id="msg_1:text"><p>total</p></div>
      <div data-context-id="msg_3:text"><p id="p">total, then total again</p></div>`);
    const words = document.getElementById("p")!.firstChild!;
    const selected = document.createRange();
    selected.setStart(words, 12);
    selected.setEnd(words, 17);
    const place = placeOf(selected, page, "total");
    expect(place).toEqual({ at: "msg_3:text", nth: 2 });
    const range = findQuoted(page, { text: "total", ...place }, rowOf(page, "msg_3:text")!)!;
    expect([range.startContainer, range.startOffset]).toEqual([words, 12]);
    // The place travels with the message and comes back out of it.
    const quote = makeQuote("main", "total", place)!;
    expect(withQuotes("why?", [quote]).split("\n")[0]).toBe("> [main conversation, msg_3:text 2]");
    expect(splitQuotes(withQuotes("why?", [quote])).quotes).toEqual([quote]);
  });

  it("looks a quote without a place up, in what is open before what is folded", () => {
    const page = scope(`<div hidden data-context-id="msg_1:text"><p>the total</p></div>
      <div data-context-id="msg_3:text"><p>a total, the total</p></div>`);
    expect(searchQuoted(page, "total")).toEqual({ at: "msg_3:text", nth: 1 });
    expect(searchQuoted(page, "the total")).toEqual({ at: "msg_3:text", nth: 1 });
    expect(searchQuoted(page, "gone")).toBeNull();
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
