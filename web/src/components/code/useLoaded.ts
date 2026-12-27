import { useEffect, useState } from "react";

/** A library that is fetched when something first needs it, and kept. */
export type Loader<T> = { load: () => Promise<T>; loaded?: T; pending?: Promise<T> };

export function loadOnce<T>(loader: Loader<T>): Promise<T> {
  loader.pending ??= loader.load().then(
    (value) => (loader.loaded = value),
    // The next one that needs it tries again.
    (error) => { loader.pending = undefined; throw error; },
  );
  return loader.pending;
}

/** The library, or undefined until it is there. */
export function useLoaded<T>(loader: Loader<T>): T | undefined {
  const [, setLoaded] = useState(loader.loaded !== undefined);
  useEffect(() => {
    // It may have arrived after this was drawn and before this ran.
    if (loader.loaded !== undefined) { setLoaded(true); return; }
    let current = true;
    loadOnce(loader).then(() => { if (current) setLoaded(true); }, () => undefined);
    return () => { current = false; };
  }, [loader]);
  return loader.loaded;
}
