import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { fitDesktop } from "./app/desktop";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "./styles.css";
import { cachedTheme, paintTheme, systemTheme } from "./theme";
import { cachedThoughtStyle, paintThoughtStyle } from "./thoughtStyle";
import { cachedTurnSteps, paintTurnSteps } from "./turnSteps";

fitDesktop();
// Paint before the first render; the saved preference replaces this once it loads.
paintTheme(cachedTheme() ?? systemTheme());
paintThoughtStyle(cachedThoughtStyle() ?? "quiet");
paintTurnSteps(cachedTurnSteps() ?? "fold");

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
