import type { t } from "../../i18n";
import type { CheckAnswer, WorkCheck } from "../../types";

type Made = CheckAnswer["made"];

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** What is different about the work, in a few words each. */
export function changesBetween(before: Made, after: Made, tr: typeof t): string[] {
  const block = (name: string) => tr(`web.block.${name}`);
  return [
    before.instructions !== after.instructions && tr("web.check.instructions"),
    ...after.blocks.filter((name) => !before.blocks.includes(name)).map((name) => `＋ ${block(name)}`),
    ...before.blocks.filter((name) => !after.blocks.includes(name)).map((name) => `－ ${block(name)}`),
    !same(before.works, after.works) && tr("web.check.works"),
    !same(before.knowledge, after.knowledge) && tr("web.check.knowledge"),
    !same(before.servers ?? [], after.servers ?? []) && tr("web.check.servers"),
    !same(before.skills ?? [], after.skills ?? []) && tr("web.check.skills"),
    before.effort !== after.effort && tr("web.check.effort"),
  ].filter((text): text is string => Boolean(text));
}

/** The same between two answers; the model is the one that did answer, whatever the work says of it. */
export function answerChanges(before: CheckAnswer, after: CheckAnswer, tr: typeof t): string[] {
  const model = before.model === after.model ? [] : [tr("web.check.model", { model: after.model })];
  return [...changesBetween(before.made, after.made, tr), ...model];
}

/** What all compared answers have in common, to say it once; empty when they differ. */
export function sharedChanges(checks: WorkCheck[], tr: typeof t): string[] {
  const all = checks.map(({ base, latest }) => base && latest && answerChanges(base, latest, tr));
  const [first, ...rest] = all.filter((changes) => changes !== null);
  return first && rest.every((changes) => same(changes, first)) ? first : [];
}

/** Whether the work has changed since it gave this answer. */
export const isStale = (answer: CheckAnswer, now: Made | null) => now !== null && !same(parts(answer.made), parts(now));

function parts(made: Made) {
  // Answers from before a work could be kept to some servers and skills say nothing of them.
  const { instructions, blocks, works, knowledge, servers = [], skills = [], model, effort } = made;
  return [instructions, blocks, works, knowledge, servers, skills, model, effort];
}
