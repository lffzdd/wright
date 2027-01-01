import { useEffect, useEffectEvent, useRef, useState } from "react";
import { api } from "../../api";
import type { ChangePatch, ChangesSummary, GitChangeScope } from "../../types";
import { sessionRows, type Group, type Row } from "./changeRows";

export type ChangeView = "git" | "turn" | "session" | "branch";
export type Selection = { group: Group; path: string };
type GroupListing = { revision?: string; rows: Row[] };
type Listing = {
  /** Counts the lists that were read, so each diff is known to be from before or after this one. */
  round?: number;
  owner: string; view: ChangeView; git?: boolean; baseline?: string; groups: Partial<Record<Group, GroupListing>>;
};
/** One open file's diff, and the `round` of the list it was fetched for. */
export type PatchState = { round: number; loading: boolean; value?: ChangePatch; error?: string };

// Staged first, as it is what a commit will contain.
export const gitGroups: GitChangeScope[] = ["staged", "unstaged"];
export const groupsOf = (view: ChangeView): Group[] => view === "git" ? gitGroups : [view];
export const errorText = (error: unknown) => error instanceof Error ? error.message : String(error);
export const keyOf = (selection: Selection) => `${selection.group}\u0000${selection.path}`;
export const sameFile = (a: Selection) => (b: Selection) => a.group === b.group && a.path === b.path;

async function readListing(sessionId: string, view: ChangeView): Promise<Listing> {
  if (view === "session" || view === "turn") {
    const result = await api.review(sessionId, { scope: view, patches: true });
    return { owner: sessionId, view,
      groups: { [view]: { revision: result.revision, rows: sessionRows(result.changes) } } };
  }
  // Each group keeps its own revision: an action is checked against the exact scope it changes.
  const scopes = groupsOf(view) as GitChangeScope[];
  const results = await Promise.all(scopes.map((scope) => api.changes(sessionId, scope, true)));
  return { owner: sessionId, view, git: results.every((item) => item.git !== false), baseline: results[0].baseline,
    groups: Object.fromEntries(scopes.map((scope, index) =>
      [scope, { revision: results[index].revision, rows: results[index].changes }])) };
}

const rowsWithGroup = (listing: Listing) => Object.entries(listing.groups).flatMap(([group, part]) =>
  (part?.rows ?? []).map((row) => ({ selection: { group: group as Group, path: row.path }, row, part })));

function request(sessionId: string, { group, path }: Selection) {
  if (group === "session" || group === "turn") return api.reviewPatch(sessionId, path, group);
  return api.patch(sessionId, path, group);
}

/**
 * The files of one view and the diffs that are open. Files whose diff came with the list open by themselves,
 * once: what the person closed stays closed when the list is read again.
 */
export function useChangeListing({ sessionId, view, sessionBusy, onListed }: {
  sessionId: string;
  view: ChangeView;
  sessionBusy: boolean;
  /** A list arrived for the uncommitted files. */
  onListed: (changes: ChangesSummary["changes"], git: boolean) => void;
}) {
  const [listing, setListing] = useState<Listing | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  // Several files can be open at once, as in a code host's review page.
  const [expanded, setExpanded] = useState<Selection[]>([]);
  const [patches, setPatches] = useState<Record<string, PatchState>>({});
  const generation = useRef(0);
  const rounds = useRef(0);
  const seen = useRef(new Set<string>());
  const wasBusy = useRef(false);

  useEffect(() => {
    ++generation.current;
    seen.current = new Set();
    setListing(null); setExpanded([]); setPatches({});
  }, [sessionId, view]);

  useEffect(() => {
    if (wasBusy.current && !sessionBusy) setRefresh((value) => value + 1);
    wasBusy.current = sessionBusy;
  }, [sessionBusy]);

  // Show the spinner only when nothing for this session and view is on screen yet; a refresh keeps the old rows.
  const startLoading = useEffectEvent(() => {
    if (!listing || listing.view !== view || listing.owner !== sessionId) setLoading(true);
  });
  const show = useEffectEvent((result: Listing) => {
    const rows = rowsWithGroup(result);
    const listed = new Set(rows.map((item) => keyOf(item.selection)));
    const fresh = rows.filter((item) => item.row.patch && !seen.current.has(keyOf(item.selection)));
    listed.forEach((key) => seen.current.add(key));
    const round = ++rounds.current;
    setListing({ ...result, round });
    setLoading(false);
    setPatches((current) => ({ ...current, ...Object.fromEntries(rows.filter((item) => item.row.patch)
      .map(({ selection, row, part }): [string, PatchState] => [keyOf(selection), {
        round, loading: false,
        value: { path: row.path, patch: row.patch!, revision: part?.revision, binary: false, truncated: false },
      }])) }));
    setExpanded((open) => {
      const kept = open.filter((selection) => listed.has(keyOf(selection)));
      const added = fresh.map((item) => item.selection).filter((item) => !kept.some(sameFile(item)));
      return kept.length === open.length && !added.length ? open : [...kept, ...added];
    });
    if (view === "git") {
      onListed([...new Map(rows.map((item) => [item.row.path, item.row])).values()], result.git !== false);
    }
  });
  useEffect(() => {
    let current = true;
    startLoading();
    setError("");
    readListing(sessionId, view).then((result) => { if (current) show(result); }).catch((reason) => {
      if (!current) return;
      setError(errorText(reason)); setLoading(false); setListing(null);
    });
    return () => { current = false; };
  }, [sessionId, view, refresh]);

  // Fetch an open file's diff when the list did not bring it and the one here is from before the files changed.
  // Until the new list says so the old ones stay, and while one loads its old text stays on screen.
  const expandedKey = expanded.map(keyOf).join("\u0001");
  // `patches` is read, not watched: a fetch result must not start another fetch.
  const fetchPatches = useEffectEvent(() => {
    if (!listing || listing.owner !== sessionId || listing.view !== view) return;
    const owner = generation.current;
    const { round = 0, groups } = listing;
    for (const selection of expanded) {
      const key = keyOf(selection);
      const held = patches[key];
      const revision = groups[selection.group]?.revision;
      if (held?.round === round || (revision && held?.value?.revision === revision)) continue;
      setPatches((current) => ({ ...current, [key]: { round, loading: true, value: current[key]?.value } }));
      // A reply for an older list, or another session, changes nothing.
      const settle = (done: { value?: ChangePatch; error?: string }) => {
        if (generation.current !== owner) return;
        setPatches((current) => current[key]?.round === round
          ? { ...current, [key]: { round, loading: false, ...done } }
          : current);
      };
      request(sessionId, selection).then((value) => settle({ value }))
        .catch((reason) => settle({ error: errorText(reason) }));
    }
  });
  useEffect(() => fetchPatches(), [expandedKey, listing]);

  return {
    owned: listing?.owner === sessionId && listing.view === view ? listing : null,
    loading, error, expanded, setExpanded, patches, generation,
    reload: () => setRefresh((value) => value + 1),
  };
}
