import { StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import App from "../App";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "../styles.css";
import "./demo.css";
import { setLocale } from "../i18n";
import { paintTheme } from "../theme";
import { paintThoughtStyle } from "../thoughtStyle";
import { paintTurnSteps } from "../turnSteps";
import { setTransport } from "../transport";
import { DemoBanner } from "./DemoBanner";
import { DemoTransport } from "./DemoTransport";
import type { DemoFixture } from "./fixture";

function DemoRoot({ fixture, transport }: { fixture: DemoFixture; transport: DemoTransport }) {
  const [generation, setGeneration] = useState(0);

  const runScenario = (scenarioId: string) => {
    const sessionId = transport.startScenario(scenarioId);
    window.location.hash = `session=${encodeURIComponent(sessionId)}`;
  };

  const resetDemo = () => {
    transport.reset();
    const welcomeId = fixture.initial_sessions[0]?.session_id ?? "";
    const hash = welcomeId ? `#session=${encodeURIComponent(welcomeId)}` : "";
    window.history.replaceState(null, "", `${location.pathname}${location.search}${hash}`);
    setGeneration((value) => value + 1);
  };

  return (
    <>
      <DemoBanner scenarios={fixture.scenarios} onRunScenario={runScenario} onReset={resetDemo} />
      <App key={generation} />
    </>
  );
}

const root = createRoot(document.getElementById("root")!);

async function boot() {
  root.render(<div className="demo-loading">Loading Wright Demo…</div>);
  try {
    const response = await fetch("./demo-fixture.json", { cache: "no-cache" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const fixture = (await response.json()) as DemoFixture;
    const prefs = fixture.bootstrap.preferences;
    const initialTheme = prefs.theme === "dark" ? "dark" : "light";
    paintTheme(initialTheme);
    setLocale(typeof prefs.interface_language === "string" ? prefs.interface_language : "zh-CN");
    paintThoughtStyle("quiet");
    paintTurnSteps("fold");

    const demoTransport = new DemoTransport(fixture);
    setTransport(demoTransport);
    const welcomeId = fixture.initial_sessions[0]?.session_id ?? "";
    if (welcomeId && !location.hash.includes("session=")) {
      window.history.replaceState(null, "", `${location.pathname}${location.search}#session=${encodeURIComponent(welcomeId)}`);
    }
    root.render(
      <StrictMode>
        <DemoRoot fixture={fixture} transport={demoTransport} />
      </StrictMode>,
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    root.render(<div className="demo-loading">Failed to load Wright demo data ({message}).</div>);
  }
}

void boot();
