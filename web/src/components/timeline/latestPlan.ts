import { createContext } from "react";

/** The call id of the session's latest applied plan update: its card starts open, earlier ones folded. */
export const LatestPlanContext = createContext<string | undefined>(undefined);
