import { useEffect } from "react";
import { onDemand } from "../components/ui/onDemand";

// What the first page does not show. Each part is its own file, fetched from the same local server.
/** Beside a session; the welcome page has none. */
export const Inspector = onDemand(() => import("../components/inspector/Inspector").then((part) => part.Inspector));
export const ToolsPage = onDemand(() => import("../components/panels/tools/ToolsPage").then((part) => part.ToolsPage));
export const SchedulesPage = onDemand(
  () => import("../components/panels/SchedulesPage").then((part) => part.SchedulesPage));
export const SearchDialog = onDemand(() => import("../components/panels/SearchDialog").then((part) => part.SearchDialog));
export const SettingsPage = onDemand(() => import("../components/panels/SettingsPage").then((part) => part.SettingsPage));

export const Workbench = onDemand(() => import("../components/works/Workbench").then((part) => part.Workbench));

export const WorksPage = onDemand(() => import("../components/works/WorksPage").then((part) => part.WorksPage));

const PARTS = [Workbench, WorksPage, Inspector, SettingsPage, SearchDialog, ToolsPage, SchedulesPage];

/**
 * Fetches the parts once the page is usable and idle, so opening one later does
 * not wait. A selected session needs the inspector sooner: it is fetched while
 * the session itself loads.
 */
export function usePartsAhead(booted: boolean, sessionSelected: boolean) {
  useEffect(() => {
    if (sessionSelected) Inspector.preload().catch(() => undefined);
  }, [sessionSelected]);
  useEffect(() => {
    if (!booted) return;
    // A part that fails here is fetched again, and reported, when it is opened.
    const fetchAll = () => PARTS.forEach((part) => { part.preload().catch(() => undefined); });
    if (!window.requestIdleCallback) {
      const timer = window.setTimeout(fetchAll, 500);
      return () => window.clearTimeout(timer);
    }
    const handle = window.requestIdleCallback(fetchAll, { timeout: 2_000 });
    return () => window.cancelIdleCallback(handle);
  }, [booted]);
}

