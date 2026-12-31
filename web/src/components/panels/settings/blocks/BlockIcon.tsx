import {
  BookOpenText, Books, BookmarkSimple, BracketsCurly, Browser, ChatCircleDots, Chats, ClockClockwise, Cube, Files,
  GitPullRequest, FileMagnifyingGlass, Globe, Image, ListChecks, NotePencil, PencilSimpleLine, Plug, Queue,
  ShieldCheck, Sparkle, Terminal, UsersThree, Wrench, type Icon,
} from "@phosphor-icons/react";
import { useBrickWork } from "../../../works/workBricks";
import { WORK_ICONS } from "../../../works/WorkIcon";

const ICONS: Record<string, Icon> = {
  basic: ShieldCheck, read: FileMagnifyingGlass, edit: PencilSimpleLine, shell: Terminal,
  plan: ListChecks, files: Files, background: Queue, git: GitPullRequest, memory: BookmarkSimple,
  skills: BookOpenText, knowledge: Books, agents: UsersThree, ask: ChatCircleDots, schedule: ClockClockwise,
  web: Globe, browser: Browser, pill: Cube, images: Image, mcp: Plug,
  project: NotePencil, habits: BracketsCurly, instructions: Chats, model: Sparkle,
};

export function BlockIcon({ id, size = 16 }: { id: string; size?: number }) {
  const fitted = useBrickWork(id);
  const Shown = (fitted ? WORK_ICONS[fitted.work.icon] : ICONS[id]) ?? Wrench;
  return <Shown size={size} aria-hidden="true" />;
}
