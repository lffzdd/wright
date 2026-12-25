import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { ModelUsageRow } from "../../../types";
import { UsageByModel } from "./UsageByModel";

afterEach(cleanup);

const row = (extra: Partial<ModelUsageRow>): ModelUsageRow => ({
  model: "gpt-6-luna", provider: "openai", billing: "plan", requests: 2,
  input_tokens: 100_000, output_tokens: 4_000, cache_read_tokens: 90_000, cache_write_tokens: 0,
  reasoning_tokens: 1_500, cost_usd: 0, unknown: 0, ...extra,
});

const currency = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

describe("UsageByModel", () => {
  it("shows each model's cache share, reasoning and how it is billed", () => {
    render(<UsageByModel currency={currency} rows={[
      row({}),
      row({ model: "deepseek-v4-flash", provider: "deepseek", billing: "key", cache_read_tokens: 10_000,
        reasoning_tokens: 0, cost_usd: 0.25 }),
      row({ model: "", provider: "", billing: "", cache_read_tokens: 0, reasoning_tokens: 0, unknown: 2 }),
    ]} />);
    const [, plan, keyed, old] = screen.getAllByRole("row");
    expect(within(plan).getByText("90% cached")).toBeTruthy();
    expect(within(plan).getByText("1.5K reasoning")).toBeTruthy();
    expect(within(plan).getByText("Plan")).toBeTruthy();
    expect(within(plan).getByText("No charge")).toBeTruthy();
    // A low cache share stands out.
    expect(within(keyed).getByText("10% cached").hasAttribute("data-low")).toBe(true);
    expect(within(keyed).getByText("$0.25")).toBeTruthy();
    expect(within(old).getByText("Not recorded")).toBeTruthy();
    expect(within(old).getByText("—")).toBeTruthy();
  });

  it("shows nothing before any request is recorded", () => {
    const { container } = render(<UsageByModel currency={currency} rows={[]} />);
    expect(container.innerHTML).toBe("");
  });
});
