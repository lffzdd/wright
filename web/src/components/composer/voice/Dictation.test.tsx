import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../../api";
import { Composer } from "../Composer";
import { emptyDraft, type Draft } from "../draft";
import { insertSpoken } from "./insertSpoken";
import { record } from "./recorder";
import { speech } from "./speech";
import { wavFrom } from "./wav";
import { messageCaret, messageText, placeMessageCaret } from "../../../testing/messageBox";

vi.mock("./recorder", () => ({ record: vi.fn() }));
vi.mock("./wav", async (original) => ({
  ...await original<typeof import("./wav")>(), toWav: vi.fn(async () => new Blob(["wav"])),
}));

let now = 0;
const recorder = { level: () => 0.5, stop: vi.fn(async () => new Blob(["x"])), cancel: vi.fn() };

beforeEach(() => {
  now = 0;
  vi.spyOn(performance, "now").mockImplementation(() => now);
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia: vi.fn() } });
  vi.mocked(record).mockReset().mockResolvedValue(recorder);
  recorder.stop.mockClear();
  recorder.cancel.mockClear();
  vi.spyOn(speech, "model").mockResolvedValue({ provider: "SiliconFlow", model: "asr" });
  vi.spyOn(speech, "writeDown").mockResolvedValue({ text: "useReducer" });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); Reflect.deleteProperty(navigator, "mediaDevices"); });

function mount(prompt = "", onManageModels?: () => void) {
  function Harness() {
    const [draft, setDraft] = useState<Draft>({ ...emptyDraft(), prompt });
    return <Composer sessionId="s" projectId="p" connection="connected" draft={draft} running={false}
      updateDraft={(_, patch) => setDraft(patch)} submit={async () => "accepted"} cancel={async () => undefined}
      onManageModels={onManageModels} />;
  }
  const rendered = render(<Harness />);
  return { ...rendered, box: screen.getByRole("textbox"), button: () => screen.getByRole("button", { name: /Dictate|End the/ }) };
}

const settle = () => act(async () => { await Promise.resolve(); await Promise.resolve(); });

describe("dictation", () => {
  it("writes what was said at the cursor when the button is let go, and says who gets the recording", async () => {
    const { box, button } = mount("Use  here");
    placeMessageCaret(box, 4);
    fireEvent.pointerDown(button(), { button: 0 });
    await screen.findByText("Let go to write it down. SiliconFlow gets the recording.");
    now = 2000;
    fireEvent.pointerUp(button());
    await waitFor(() => expect(messageText(box)).toBe("Use useReducer here"));
    expect(messageCaret(box)).toBe(14);
    expect(speech.writeDown).toHaveBeenCalledWith(expect.any(Blob), "s", "p");
  });

  it("goes on after a short press until the next one", async () => {
    const { box, button } = mount();
    fireEvent.pointerDown(button(), { button: 0 });
    await screen.findByText(/Let go/);
    now = 100;
    fireEvent.pointerUp(button());
    await screen.findByText(/Press again/);
    now = 3000;
    fireEvent.pointerDown(button(), { button: 0 });
    await waitFor(() => expect(messageText(box)).toBe("useReducer"));
  });

  it("is held with Control+M, and Escape discards the recording", async () => {
    const { box } = mount();
    fireEvent.keyDown(box, { code: "KeyM", key: "m", ctrlKey: true });
    await screen.findByText(/Let go/);
    fireEvent.keyDown(box, { code: "KeyM", key: "m", ctrlKey: true, repeat: true });
    fireEvent.keyDown(box, { key: "Escape" });
    expect(recorder.cancel).toHaveBeenCalled();
    now = 2000;
    fireEvent.keyUp(box, { code: "KeyM", key: "m" });
    await settle();
    expect(speech.writeDown).not.toHaveBeenCalled();
    fireEvent.keyDown(box, { code: "KeyM", key: "m", ctrlKey: true });
    await screen.findByText(/Let go/);
    now = 4000;
    fireEvent.keyUp(box, { key: "Control" });
    await waitFor(() => expect(messageText(box)).toBe("useReducer"));
  });

  it("leads to the settings before anything is recorded when no model is chosen", async () => {
    vi.mocked(speech.model).mockRejectedValue(new ApiError("No speech model is chosen yet.", 409));
    const settings = vi.fn();
    const { button } = mount("", settings);
    fireEvent.pointerDown(button(), { button: 0 });
    expect((await screen.findByRole("alert")).textContent).toBe("No speech model is chosen yet.");
    expect(record).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Model settings" }));
    expect(settings).toHaveBeenCalled();
  });

  it.each([
    ["NotAllowedError", /may not use the microphone/], ["NotFoundError", /No microphone/], ["NotReadableError", /in use/],
  ])("explains %s", async (name, text) => {
    vi.mocked(record).mockRejectedValue(new DOMException("x", name));
    const { button } = mount();
    fireEvent.pointerDown(button(), { button: 0 });
    expect((await screen.findByRole("alert")).textContent).toMatch(text);
  });

  it("keeps the recording when there is no connection, and sends it again", async () => {
    vi.mocked(speech.writeDown).mockRejectedValueOnce(new TypeError("Failed to fetch"));
    const { box, button } = mount();
    fireEvent.pointerDown(button(), { button: 0 });
    await screen.findByText(/Let go/);
    now = 2000;
    fireEvent.pointerUp(button());
    expect((await screen.findByRole("alert")).textContent).toMatch(/still here/);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(messageText(box)).toBe("useReducer"));
    expect(record).toHaveBeenCalledTimes(1);
  });

  it("closes the microphone when the composer goes away", async () => {
    const { button, unmount } = mount();
    fireEvent.pointerDown(button(), { button: 0 });
    await screen.findByText(/Let go/);
    unmount();
    expect(recorder.cancel).toHaveBeenCalled();
  });
});

it.each([
  ["", 0, "你好", "你好"], ["改", 1, "一下", "改一下"], ["Fix", 3, "this", "Fix this"],
  ["运行", 2, "pytest", "运行pytest"], ["a c", 2, "b", "a b c"], ["(", 1, "x", "(x"],
])("joins %j at %i with %j", (value, at, said, whole) => {
  expect(insertSpoken(value, at, at, said).value).toBe(whole);
});

it("writes 16-bit mono WAV", async () => {
  const file = new FileReader();
  const read = new Promise((resolve) => { file.onload = resolve; });
  file.readAsArrayBuffer(wavFrom(new Float32Array([0, 1, -2])));
  await read;
  const view = new DataView(file.result as ArrayBuffer);
  expect([view.getUint32(24, true), view.getUint16(22, true), view.getUint32(40, true)]).toEqual([16_000, 1, 6]);
  expect([view.getInt16(44, true), view.getInt16(46, true), view.getInt16(48, true)]).toEqual([0, 32767, -32768]);
});
