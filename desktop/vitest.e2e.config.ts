import { defineConfig } from "vitest/config";

export default defineConfig({ test: { include: ["tests/**/*.e2e.ts"], testTimeout: 90_000, hookTimeout: 30_000,
  expect: { poll: { timeout: 15_000 } } } });
