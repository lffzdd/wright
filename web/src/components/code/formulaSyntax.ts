import type { Code, Construct, Effects, Extension, State, TokenizeContext, TokenType } from "micromark-util-types";

const DOLLAR = 36;
const BACKSLASH = 92;
/** What ends a formula, by the character after the backslash that begins it: `\(` and `\[`. */
const BRACKETS: Record<number, number> = { 40: 41, 91: 93 };

// micromark's types list the names of its own tokens only.
const FORMULA = "formula" as TokenType;
const MARK = "formulaMark" as TokenType;
const VALUE = "formulaValue" as TokenType;

const isLineEnd = (code: Code): code is number => code !== null && code < -2;
const isSpace = (code: Code) => code === -2 || code === -1 || code === 32;
const isWord = (code: Code) => code !== null && code > 0 && /[a-z0-9_({]/i.test(String.fromCharCode(code));

function consumeAs(effects: Effects, type: TokenType, code: Code) {
  effects.enter(type);
  effects.consume(code);
  effects.exit(type);
}

/**
 * `$x$` in a line. Money and shell variables have dollars too, so no space may stand inside the marks,
 * and neither a letter nor a digit right outside them: `$5 and $10`, `$HOME:$PATH`.
 */
const SINGLE: Construct = {
  name: "formulaSingle",
  previous: (code) => code !== DOLLAR && !isWord(code),
  tokenize(effects, ok, nok) {
    let last: Code = null;
    const value: State = (code) => {
      // A dollar that code follows is not the start of a formula.
      if (code === null || isLineEnd(code) || code === 96) return nok(code);
      if (code === DOLLAR) return isSpace(last) ? nok(code) : close(code);
      last = code;
      effects.consume(code);
      return code === BACKSLASH ? escaped : value;
    };
    const escaped: State = (code) => {
      if (code === null || isLineEnd(code)) return nok(code);
      last = code;
      effects.consume(code);
      return value;
    };
    const close: State = (code) => {
      effects.exit(VALUE);
      consumeAs(effects, MARK, code);
      effects.exit(FORMULA);
      return (next) => (next === DOLLAR || isWord(next) ? nok(next) : ok(next));
    };
    return (dollar) => {
      effects.enter(FORMULA);
      consumeAs(effects, MARK, dollar);
      return (code) => {
        if (code === null || isLineEnd(code) || isSpace(code) || code === DOLLAR) return nok(code);
        effects.enter(VALUE);
        return value(code);
      };
    };
  },
};

/** The character that ends a formula, after `begin`, or undefined when `second` does not begin one. */
type EndOf = (second: Code) => number | undefined;
const doubleDollar: EndOf = (code) => (code === DOLLAR ? DOLLAR : undefined);
const anyBracket: EndOf = (code) => (code === null ? undefined : BRACKETS[code]);
const squareBracket: EndOf = (code) => (code === 91 ? BRACKETS[code] : undefined);

/**
 * A formula between marks of two characters. One in the `flow` of blocks has lines of its own; like a block of
 * code it goes on to the end of the text when its end is missing.
 */
function between(begin: number, endOf: EndOf, flow: boolean) {
  return function tokenize(this: TokenizeContext, effects: Effects, ok: State, nok: State): State {
    let end: number | undefined;
    let open = false;
    // Only its marks on the first line, as a formula of several lines begins.
    let bare = true;
    const leaveValue = () => {
      if (open) effects.exit(VALUE);
      open = false;
    };
    const finish: State = (code) => {
      effects.exit(FORMULA);
      return ok(code);
    };
    const content: State = (code) => {
      if (code === null || isLineEnd(code)) return lineEnd(code);
      if (code !== begin) return data(code);
      leaveValue();
      return effects.attempt({ tokenize: closing, partial: true }, closed, data)(code);
    };
    const lineEnd: State = (code) => {
      leaveValue();
      // A paragraph only asks whether it ends here, and the first line has said so.
      if (flow && this.interrupt) return bare ? ok(code) : nok(code);
      if (code === null) return flow ? finish(code) : nok(code);
      if (flow) return effects.attempt({ tokenize: nextLine, partial: true }, content, finish)(code);
      consumeAs(effects, "lineEnding", code);
      return content;
    };
    const data: State = (code) => {
      if (!open) effects.enter(VALUE);
      open = true;
      bare = false;
      effects.consume(code);
      return code === BACKSLASH ? escaped : content;
    };
    const escaped: State = (code) => {
      if (code === null || isLineEnd(code)) return content(code);
      effects.consume(code);
      return content;
    };
    const closing = (inner: Effects, yes: State, no: State): State => (code) => {
      inner.enter(MARK);
      inner.consume(code);
      return (next) => {
        if (next !== end) return no(next);
        inner.consume(next);
        inner.exit(MARK);
        return yes;
      };
    };
    const closed: State = (code) => {
      if (flow && isSpace(code)) {
        consumeAs(effects, "whitespace", code);
        return closed;
      }
      // Text after the end makes this a part of a sentence, not a block.
      return flow && code !== null && !isLineEnd(code) ? nok(code) : finish(code);
    };
    const nextLine = (inner: Effects, yes: State, no: State): State => (code) => {
      consumeAs(inner, "lineEnding", code);
      return (next) => (this.parser.lazy[this.now().line] ? no(next) : yes(next));
    };
    return (first) => {
      effects.enter(FORMULA);
      effects.enter(MARK);
      effects.consume(first);
      return (second) => {
        end = endOf(second);
        if (end === undefined) return nok(second);
        effects.consume(second);
        effects.exit(MARK);
        return content;
      };
    };
  };
}

/** `brackets` also reads `\(x\)` and `\[x\]`, which models write. In a file they are brackets that mean themselves. */
export function formulaSyntax(brackets: boolean): Extension {
  const flow: Extension["flow"] = {
    [DOLLAR]: { name: "formulaDollars", concrete: true, tokenize: between(DOLLAR, doubleDollar, true) },
  };
  const text: Extension["text"] = {
    [DOLLAR]: [{ name: "formulaDollars", tokenize: between(DOLLAR, doubleDollar, false) }, SINGLE],
  };
  if (brackets) {
    flow[BACKSLASH] = { name: "formulaBrackets", concrete: true, tokenize: between(BACKSLASH, squareBracket, true) };
    text[BACKSLASH] = { name: "formulaBrackets", tokenize: between(BACKSLASH, anyBracket, false) };
  }
  return { flow, text };
}
