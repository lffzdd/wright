import { StrictMode, useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import App from "../App";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "../styles.css";
import "./demo.css";
import { setLocale, type Locale } from "../i18n";
import { paintTheme } from "../theme";
import { paintThoughtStyle } from "../thoughtStyle";
import { paintTurnSteps } from "../turnSteps";
import { setTransport } from "../transport";
import { DemoBanner } from "./DemoBanner";
import { DemoTransport } from "./DemoTransport";
import type { DemoFixture } from "./fixture";

const fixtureCache = new Map<Locale, DemoFixture>();

function initialLocaleFromUrl(): Locale {
  const param = new URLSearchParams(window.location.search).get("lang") ?? "";
  return param.toLowerCase().startsWith("zh") ? "zh-CN" : "en";
}

function updateUrlLocale(locale: Locale): void {
  const params = new URLSearchParams(window.location.search);
  if (locale === "en") params.delete("lang");
  else params.set("lang", locale);
  const query = String(params);
  const next = `${location.pathname}${query ? `?${query}` : ""}${location.hash}`;
  window.history.replaceState(null, "", next);
}

async function loadFixture(locale: Locale): Promise<DemoFixture> {
  const cached = fixtureCache.get(locale);
  if (cached) return cached;
  const response = await fetch(`./demo-fixture.${locale}.json`, { cache: "no-cache" });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  const data = (await response.json()) as DemoFixture;
  fixtureCache.set(locale, data);
  return data;
}

interface LoadedDemo {
  locale: Locale;
  fixture: DemoFixture;
  transport: DemoTransport;
  generation: number;
}

function DemoShell() {
  const [loaded, setLoaded] = useState<LoadedDemo | null>(null);
  const [error, setError] = useState("");

  const mountLocale = useCallback(async (locale: Locale, keepTheme?: "dark" | "light") => {
    try {
      const fixture = await loadFixture(locale);
      const prefs = fixture.bootstrap.preferences;
      const theme = keepTheme ?? (prefs.theme === "dark" ? "dark" : "light");
      fixture.bootstrap.preferences = { ...prefs, theme, interface_language: locale };
      paintTheme(theme);
      setLocale(locale);
      paintThoughtStyle("quiet");
      paintTurnSteps("fold");
      updateUrlLocale(locale);

      const transport = new DemoTransport(fixture, {
        onLocaleChange: (next) => {
          const currentTheme = document.documentElement.classList.contains("dark") ? "dark" : "light";
          void mountLocale(next, currentTheme);
        },
      });
      setTransport(transport);
      const welcomeId = fixture.initial_sessions[0]?.session_id ?? "";
      if (welcomeId) {
        const query = location.search;
        window.history.replaceState(
          null,
          "",
          `${location.pathname}${query}#session=${encodeURIComponent(welcomeId)}`,
        );
      }
      setLoaded((prev) => ({ locale, fixture, transport, generation: (prev?.generation ?? 0) + 1 }));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    void mountLocale(initialLocaleFromUrl());
  }, [mountLocale]);

  if (error) return <div className="demo-loading">Failed to load Wright demo ({error}).</div>;
  if (!loaded) return <div className="demo-loading">Loading Wright Demo…</div>;

  const runScenario = (scenarioId: string) => {
    const sessionId = loaded.transport.startScenario(scenarioId);
    window.location.hash = `session=${encodeURIComponent(sessionId)}`;
  };

  const resetDemo = () => {
    loaded.transport.reset();
    const welcomeId = loaded.fixture.initial_sessions[0]?.session_id ?? "";
    const hash = welcomeId ? `#session=${encodeURIComponent(welcomeId)}` : "";
    window.history.replaceState(null, "", `${location.pathname}${location.search}${hash}`);
    setLoaded((prev) => (prev ? { ...prev, generation: prev.generation + 1 } : prev));
  };

  const switchLocale = (next: Locale) => {
    const currentTheme = document.documentElement.classList.contains("dark") ? "dark" : "light";
    void mountLocale(next, currentTheme);
  };

  return (
    <>
      <DemoBanner
        scenarios={loaded.fixture.scenarios}
        locale={loaded.locale}
        onRunScenario={runScenario}
        onReset={resetDemo}
        onSwitchLocale={switchLocale}
      />
      <App key={`${loaded.locale}-${loaded.generation}`} />
    </>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <DemoShell />
  </StrictMode>,
);
