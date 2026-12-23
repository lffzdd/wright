import { describe, expect, it } from "vitest";
import { sentText, splitSentText } from "./sentText";

describe("splitSentText", () => {
  it("tells typed words from the files added to them", () => {
    const sent = "read these\n\n[attached file a b.pdf size=12 at /tmp/s/attachments/a b.pdf]\n\n"
      + "[attached file notes.md size=4]\nbody\n\n[file src/x.py sha256=ab12 captured]\nx = 1";
    expect(splitSentText(sent)).toEqual({ typed: "read these", files: ["a b.pdf", "notes.md", "src/x.py"] });
    expect(sentText(sent)).toBe("read these\n\na b.pdf, notes.md, src/x.py");
  });

  it("does not repeat a file that the text mentions, and leaves other brackets alone", () => {
    expect(splitSentText("fix @[a.py]\n\n[file a.py sha256=ab captured]\nx").files).toEqual([]);
    expect(splitSentText("a [file x] in text")).toEqual({ typed: "a [file x] in text", files: [] });
  });

  it("reads messages of older versions", () => {
    expect(splitSentText("[attached file x.bin sha256=ab12 size=3 binary]")).toEqual({ typed: "", files: ["x.bin"] });
  });
});
