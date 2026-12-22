import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { onDemand } from "./onDemand";

const Greeting = ({ name }: { name: string }) => <p>Hello {name}</p>;

afterEach(cleanup);

describe("onDemand", () => {
  it("fetches the part when it is first shown, once for all its places", async () => {
    const load = vi.fn(async () => Greeting);
    const Part = onDemand(load);
    expect(load).not.toHaveBeenCalled();
    render(<><Part name="Ada" /><Part name="Lin" /></>);
    expect(await screen.findByText("Hello Ada")).toBeTruthy();
    expect(screen.getByText("Hello Lin")).toBeTruthy();
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("shows a preloaded part in the first render, so nothing flickers", async () => {
    const Part = onDemand(async () => Greeting);
    await Part.preload();
    render(<Part name="Ada" />);
    expect(screen.getByText("Hello Ada")).toBeTruthy();
  });

  it("says when the part cannot be fetched, and tries again the next time", async () => {
    const load = vi.fn<() => Promise<typeof Greeting>>()
      .mockRejectedValueOnce(new Error("404"))
      .mockResolvedValueOnce(Greeting);
    const Part = onDemand(load);
    const first = render(<Part name="Ada" />);
    expect((await screen.findByRole("alert")).textContent).toContain("could not be loaded");
    first.unmount();
    render(<Part name="Ada" />);
    expect(await screen.findByText("Hello Ada")).toBeTruthy();
  });
});
