import { getPlatformSupport, spawn } from "@microsoft/mxc-sdk/v1";
import { createInterface } from "node:readline";
import { desktop } from "./policy.mjs";

if (getPlatformSupport().isolationTier !== "base-container") {
  throw new Error("Microsoft MXC ProcessContainer unavailable on this Windows build");
}
// A closed pipe cancels the workload even if the controller died.
const input = createInterface({ input: process.stdin });
let child;
let cancelled = false;
input.on("close", () => {
  cancelled = true;
  child?.kill();
});
input.once("line", async line => {
  try {
    const { command, workingDirectory, environment, filesystem, online } = JSON.parse(line);
    const mode = online === true ? "allow" : "deny";
    child = await spawn({
      ...desktop, command, workingDirectory, environment, filesystem,
      network: { egress: { default: mode }, ingress: { hostLoopback: mode } },
    });
    if (cancelled) child.kill();
    child.standardInput?.end();
    child.standardOutput?.pipe(process.stdout, { end: false });
    child.standardError?.pipe(process.stderr, { end: false });
    const result = await child.wait();
    process.exitCode = result.exitCode;
  } catch (error) {
    console.error("MXC launch failed", error.message);
    process.exitCode = 1;
  } finally {
    const finished = child;
    child = undefined;
    await finished?.dispose();
    input.close();
    process.stdin.destroy();
  }
});
