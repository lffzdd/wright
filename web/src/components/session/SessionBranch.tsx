import type { useGitStatus } from "../../app/useGitStatus";
import { useMoveSession, type MoveSession } from "../../app/useMoveSession";
import type { SessionSummary } from "../../types";
import { BranchChip } from "./ConversationHeader";

/** The branch in view, and for an open session the way to another directory. */
export function SessionBranch({ session, repo, git, move }: {
  session: SessionSummary | undefined;
  /** Whether the project is a Git repository. */
  repo: unknown;
  git: ReturnType<typeof useGitStatus>;
  move: MoveSession;
}) {
  const menu = useMoveSession({
    session, git: Boolean(repo), uncommitted: git.uncommitted,
    move: (...choice) => move(...choice).then(git.refreshNow),
  });
  return <BranchChip branch={git.branch} uncommitted={git.uncommitted} menu={menu} />;
}
