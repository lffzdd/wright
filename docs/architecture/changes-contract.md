# Changes review contract

## User behavior

- The panel has four views. The default Git view lists uncommitted changes in
  two groups: `staged` (index compared with HEAD) and `unstaged` (disk compared
  with the index, plus untracked files). A partially staged file appears in
  both groups, each showing and acting on its own part. The `session` view
  compares recorded task writes to their first before snapshot and is never
  mixed with Git changes. The `turn` view holds only what the newest turn did,
  and the `branch` view compares the files on disk, open work included, with the
  commit where the branch left the main one. On the main branch itself that is
  what was not pushed. Both are for reading: they offer no actions.
- Files open by themselves when the listing brought their diff. A long diff, a
  binary file, and files after 3000 changed lines stay closed until asked for.
  A file the user closed stays closed when the list is read again.
- Each group reads its scope separately and keeps that scope's revision. A
  file's selected diff and actions use the group it was selected from: the
  staged group unstages and commits; the unstaged group stages and discards
  (back to the staged version). The `working` scope stays in the API for
  callers that need one combined list, but the panel does not act on it.
- The view's file count counts distinct paths, so a partially staged file
  counts once.
- New folders list individual files. Rename metadata preserves both paths.
- Empty, failed, unsupported, binary and oversized states are distinct.
- Keeping edits needs no Accept action. Git staging is explicitly named.
- File/hunk stage, unstage and discard operate on the selected group's Git scope.
  Session undo restores task-before bytes without changing the Git index/HEAD.
- Mutations validate an expected revision, reject busy sessions, and do not
  silently overwrite external edits. Batch undo/discard preflight every path
  before changing any path. Protect symlinks and paths outside the execution root.
- Commit uses the staged scope and a nonempty user-entered message. No push.
- File and line feedback adds context to the existing composer draft. It does
  not automatically submit a turn.
- Refresh, session switches and resume preserve ownership; stale requests do not
  update another session or scope. Task history does not claim Git is dirty.

## Files and rewinding

Editing or regenerating a message drops its turn and everything after it. The
dialog lists the files those turns changed and offers to restore them.

- `GET /sessions/{id}/rewind/files?message_id=` returns `{files, revision}`.
  Each file has `action` `restore`, `delete` (created since), `unchanged` or
  `blocked` with a `reason`. `POST /sessions/{id}/rewind` restores files only
  when it gets that `revision` as `files_revision`.
- In the terminals, `/rewind` does the same through `SessionService.take_back`,
  which returns the message to the input line instead of sending it again. Its
  images are attached to the next message; other added files are only named.
- A file goes back to its bytes and mode just before the first dropped call
  that wrote it, so edits made before that call stay, the user's own included.
- A file is blocked when anything else wrote it since that call, when a call
  that stays wrote it later, when its path was committed since, or when its
  bytes were not kept (binary, oversized, older journals). All paths of a
  rename, or of a chain of renames, share one outcome.
- What changed while a command ran in the background is blocked here and in the
  session undo: the user may have typed it, and contents do not tell. Changes
  from before the command moved to the background stay undoable. A foreground
  command gets every change made while it ran, a save in an editor included.
- Blocked files are listed before the user confirms and do not stop the others.
  A stale revision or a failed write restores nothing and keeps the conversation.
- Dropped calls leave the session view; earlier task edits stay undoable.
- Not covered: files Git ignores or outside the execution root that a shell
  command changed, files changed by subagents, which keep their own journal,
  and what a shell command changed before Wright was killed in the middle of it.

## Git API

`GET /sessions/{id}/changes?scope=working|unstaged|staged|branch&patches=true`

`patches` adds `patch` to each file that is short enough to open at once
(`workspace/opened_diffs.py`). `baseline` names what the files are compared with.

Returns `{scope, baseline, environment, local_warning, git, revision, changes}`.
Each change has `{path, old_path?, status, untracked, staged, unstaged,
additions, deletions, binary, truncated, size}`. `revision` is an opaque token
covering the actual current Git/index/file state of this scope.

`GET /sessions/{id}/changes/{path}?scope=working|unstaged|staged|branch`

Returns the same file fields plus `{patch, revision}`. Patch paths are relative.

`POST /sessions/{id}/changes/actions`

Body `{action: stage|unstage|discard|commit, scope, paths, expected_revision,
hunk?: number, message?: string, confirm?: boolean}`. Hunk is a zero-based index
into the exact current server diff; one path is required for a hunk action.
Discard and commit require `confirm:true`. Commit commits the existing index;
it never stages additional files. Return `{applied, results?, error?}`; stale or
busy operations fail with a descriptive API error. Capabilities/unsupported
file-hunk combinations must fail safely rather than approximate.

## Session API

Keep `GET /sessions/{id}/review` and `POST /review/revert`. Add
`GET /sessions/{id}/review/patch?path=...` (place before generic/competing routes).

Both take `scope=turn` for the newest turn alone, and the list takes `patches`.
Review returns `{changes, revision, ...}` with existing fields plus
`additions`, `deletions`, `binary`, `truncated`, and `can_revert`/`reason`.
Current file hashes must be read for journal-known paths even when Git is clean.
Session patch returns `{path, patch, binary, truncated, revision}` using stored
task-before/task-after snapshots, never HEAD. Conflict/history is explicitly
represented and not rewritten as task ownership. Revert accepts
`{confirm:true, paths, expected_revision}` and validates it. Existing accept API
can stay internal, but the new UI does not expose review markers as acceptance.
Use shared directory coordination and file locks for mutations; preserve index,
HEAD, unrelated files and preexisting user bytes. Add busy and stale protection.

## Acceptance

Test real temporary Git repositories and actual bytes/index/HEAD: dirty-before
task undo, later user/session edits, staged and unstaged same-file changes,
commit without false conflict, new folders, staged/unstaged renames, hunk actions,
batch failure without partial writes, stale requests, missing worktree and resume.
Run scoped and relevant full tests/typecheck/build. Finally build and inspect the
real application in the browser at normal and narrow widths. Mock component tests
are useful but do not replace API/Git integration or rendered UI verification.

## Safety boundaries

Safety boundaries are explicit in the UI: binary/oversized or missing snapshots,
external changes, committed history, and legacy records without a verifiable
Git baseline cannot use session undo. Git hunk actions require a supported text
diff; file actions never approximate a failed hunk. Scope validation and version
checks reject stale operations. No push or external publication is performed.

## Opening a file in an editor

`POST /sessions/{id}/file/open` with `{path, line?}` opens a file of the project
in a code editor on the computer that runs Wright. `ui.file_editor` picks the
editor. A file is never handed to the system by its type, which could run it.
