import type { SessionSummary, Work } from "../../types";
import { rowTime } from "../session/session";
import { DEFAULT_WORK } from "../../app/useWorkEditor";

/** What can be named with `@` besides files. */
export type MentionSources = {
  works: Work[];
  sessions: SessionSummary[];
  /** The preset of the next conversation. */
  current: string;
};

/** How many of each are offered: the files follow below them, and a word more finds the rest. */
const SHOWN = { presets: 4, conversations: 3 };
const ID_LENGTH = 6;

/** What one message box offers: the preset and the conversation it belongs to are left out. */
export function mentionRows(
  { works, sessions, current }: MentionSources, query: string,
  { sessionId, projectId, titleOf }: {
    sessionId: string; projectId?: string | null; titleOf: (session: SessionSummary) => string;
  },
) {
  const here = sessions.find((session) => session.session_id === sessionId);
  const own = here ? here.work || DEFAULT_WORK : current;
  const wanted = query.toLowerCase();
  const fits = (text: string) => text.toLowerCase().includes(wanted);
  const inProject = (session: SessionSummary) => !projectId || !session.project_id || session.project_id === projectId;
  // Those the person made come before those that come with Wright.
  const presets = works.filter(({ id, name }) => id !== own && id !== DEFAULT_WORK && fits(name))
    .sort((one, other) => Number(one.builtin) - Number(other.builtin)).slice(0, SHOWN.presets);
  const others = sessions.filter((session) => session !== here && inProject(session))
    .map((session) => ({ session, title: titleOf(session) })).filter(({ title }) => fits(title));
  return {
    presets: presets.map((work) => ({
      id: `preset:${work.id}`, group: "preset" as const, label: work.name, hint: work.description, work, token: work.name,
    })),
    conversations: others.slice(0, SHOWN.conversations).map(({ session, title }) => ({
      id: `conversation:${session.session_id}`, group: "conversation" as const, label: title, hint: rowTime(session.talked_at),
      // The id tells which one of that name; brackets would end it early.
      token: `${title.replace(/[[\]\s]+/g, " ").trim().slice(0, 40).trim()} #${session.session_id.slice(0, ID_LENGTH)}`,
    })),
  };
}

const TOKEN = /(@\[[^\]\n]+\])/;
/** An "@" inside a word or an address, as in name@example.com, refers to no file. */
const BARE = /((?<![\w.+/-])@(?:[\w.-]+\/)*[\w.-]+)/;
const PARTS = new RegExp(`${TOKEN.source}|${BARE.source}`, "g");

/** A sent text in pieces; what it names is shown without the brackets and the id. */
export function namedParts(text: string): Array<{ text: string; named: boolean }> {
  return text.split(PARTS).filter(Boolean).map((part) => {
    if (TOKEN.test(part)) return { text: `@${part.slice(2, -1).replace(/ #[0-9a-f]{6,12}$/, "")}`, named: true };
    return { text: part, named: BARE.test(part) };
  });
}
