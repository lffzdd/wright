import { useEffect, useEffectEvent, useRef, useState } from "react";
import { Bell, CaretDown } from "@phosphor-icons/react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { Reminder } from "../../types";
import { describeMoment } from "../panels/trigger";
import { MenuButton } from "../ui/Menu";
import { againChoices } from "./again";

const POLL_MS = 5_000;
/** Later than this it says when it was meant for. */
const LATE_SECONDS = 300;

const keyOf = (item: Reminder) => `${item.run_id}:${item.told_at}`;

/** What the person wanted to be reminded of, in any project, until they answer it. */
export function Reminders({ ready, notify, project, sessions, openSession, onError }: {
  ready: boolean;
  notify: boolean;
  project: string;
  sessions: Array<{ session_id: string }>;
  openSession: (sessionId: string) => Promise<void>;
  onError: (error: unknown) => void;
}) {
  const tr = useT();
  const [items, setItems] = useState<Reminder[]>([]);
  /** Answered here, also while a list from before is on its way. */
  const [answered, setAnswered] = useState<ReadonlySet<string>>(new Set());
  const told = useRef<Set<string> | null>(null);
  const take = useEffectEvent((next: Reminder[]) => {
    const before = told.current;
    told.current = new Set(next.map(keyOf));
    setItems(next);
    // What was due when the page opened is on it already.
    if (!before || !notify || typeof Notification === "undefined" || Notification.permission !== "granted") return;
    for (const item of next.filter((row) => !before.has(keyOf(row)))) {
      const notice = new Notification(item.text, { body: item.project, tag: item.run_id });
      notice.onclick = () => window.focus();
    }
  });
  useEffect(() => {
    if (!ready) return undefined;
    let live = true, asking = false;
    const load = () => {
      // One at a time: an answer that comes late would bring back what is over.
      if (asking) return;
      asking = true;
      api.reminders().then((next) => { if (live) take(next); }, () => undefined).finally(() => { asking = false; });
    };
    load();
    const timer = window.setInterval(load, POLL_MS);
    return () => { live = false; window.clearInterval(timer); };
  }, [ready]);

  const answer = (item: Reminder, againAt?: number) => {
    const key = keyOf(item);
    setAnswered((now) => new Set(now).add(key));
    api.answerReminder(item, againAt).catch((error: unknown) => {
      setAnswered((now) => new Set([...now].filter((other) => other !== key)));
      onError(error);
    });
  };
  const open = (item: Reminder) => { answer(item); openSession(item.session_id).catch(onError); };
  const shown = items.filter((item) => !answered.has(keyOf(item)));
  if (!shown.length) return null;
  return <section className="reminders" aria-label={tr("web.reminders.title")} aria-live="polite">
    {shown.map((item) => {
      const late = item.told_at === item.due_at && Date.now() / 1000 - item.due_at > LATE_SECONDS;
      const when = describeMoment(item.due_at, tr);
      return <article className="reminder" key={item.run_id}>
        <Bell size={16} weight="fill" />
        <div className="reminder-body">
          <p className="reminder-text">{item.text}</p>
          <p className="reminder-when">
            {late ? tr("web.reminders.late", { when }) : when}{item.project_id !== project && ` · ${item.project}`}
          </p>
          <div className="reminder-actions">
            <button type="button" className="button primary" onClick={() => answer(item)}>{tr("web.reminders.known")}</button>
            <MenuButton className="button" align="start" label={tr("web.reminders.later")}
              items={() => againChoices(new Date()).map(({ name, at }) => ({
                label: tr(`web.reminders.again.${name}`), onSelect: () => answer(item, at),
              }))}>{tr("web.reminders.later")}<CaretDown size={11} /></MenuButton>
            {sessions.some((session) => session.session_id === item.session_id)
              && <button type="button" className="button" onClick={() => open(item)}>{tr("web.reminders.open")}</button>}
          </div>
        </div>
      </article>;
    })}
  </section>;
}
