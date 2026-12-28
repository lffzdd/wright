import { createContext, useContext } from "react";

/**
 * Starts the session if it is only looked at. A saved session shows everything it holds without running,
 * so only what changes something waits for this first.
 */
export const WakeContext = createContext<() => Promise<unknown>>(() => Promise.resolve());
export const useWake = () => useContext(WakeContext);
