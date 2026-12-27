import { render, screen } from "@testing-library/react";
import { useLayoutEffect } from "react";
import { expect, it } from "vitest";
import { useLoaded, type Loader } from "./useLoaded";

it("draws again when the library arrives between the first drawing and its effect", async () => {
  const loader: Loader<string> = { load: () => new Promise(() => undefined) };
  const Probe = () => {
    const value = useLoaded(loader);
    useLayoutEffect(() => { loader.loaded = "ready"; }, []);
    return <p>{value ?? "source"}</p>;
  };
  render(<Probe />);
  expect(await screen.findByText("ready")).toBeTruthy();
});
