"""A copy of a project for one conversation that is thrown away with it.

Unlike a worktree it shares nothing that can be written. It has the files as they are, also those nobody
committed, and in a Git project a repository of its own with the same branches, staged files and history. The
history is read from the original's objects; commits and branches made in the copy stay there. It has no remote,
so there is nowhere to push to, and neither the original's Git settings nor its hooks.

What was changed is told from two pictures of the files. They are kept beside the copy in a Git folder that
nothing in the copy can reach, so whatever was done to the copy's own repository runs nothing here.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import time
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from ...core.git import git_command
from ...core.logger import get_logger
from ...core.paths import project_copies_dir
from ...domain.model.workspace.copy import MAX_CHANGES, ProjectCopyError, short_changes
from ...domain.model.workspace.project import ProjectContext
from .worktree_files import included_files

logger = get_logger(__name__)

MAX_FILES = 20_000
MAX_BYTES = 300_000_000
_GIT_SECONDS = 30
_LEFT_BEHIND_SECONDS = 86_400
_PICTURES = "pictures.git"
_PACKAGES = "node_modules"
# How the files are written on this disk; everything else of the original's settings stays there.
_FILE_SETTINGS = ("core.autocrlf", "core.eol", "core.filemode", "core.symlinks")


class ProjectCopies:
    def __init__(self, project_root: Path) -> None:
        self._project = project_root.expanduser().resolve()

    def create(self, session_id: str, start: Mapping[str, str | None] | None = None) -> ProjectContext:
        """``start`` has files that are to be as given rather than as they are now, and None for one that is not there.

        Raises ``ProjectCopyError``, and then leaves nothing behind.
        """
        if os.name != "posix":
            raise ProjectCopyError("system", "copies are not made on this system")
        folder = self._folder(session_id)
        try:
            folder.mkdir(parents=True)
            return self._create(folder.resolve(), start or {})
        except BaseException as exc:
            self.remove(session_id)
            if isinstance(exc, (OSError, subprocess.SubprocessError)):
                raise ProjectCopyError("failed", str(exc)) from exc
            raise

    def _create(self, folder: Path, start: Mapping[str, str | None]) -> ProjectContext:
        top = self._repository()
        source = top or self._project
        # The agent sees the name of its folder.
        target = folder / source.name
        names = _in_repository(top) if top is not None else _everything(source)
        if top is not None:
            here = self._project.relative_to(top)
            names += [str(here / name) for name in included_files(self._project)]
        _within_limits(source, names)
        target.mkdir()
        _copy(source, target, names)
        packages = _link_packages(source, target, names)
        if top is not None:
            _give_repository(top, target, packages)
        root = target / self._project.relative_to(source)
        root.mkdir(parents=True, exist_ok=True)
        for name, text in start.items():
            _put(root, name, text)
        pictures = folder / _PICTURES
        _git(folder, "init", "-q", "--bare", "--template=", str(pictures))
        (pictures / "info").mkdir(exist_ok=True)
        (pictures / "info" / "exclude").write_text(_as_patterns(packages), encoding="utf-8")
        return ProjectContext(
            project_root=self._project, execution_root=root, environment="copy", base_commit=_picture(pictures, target),
        )

    def changes(self, context: ProjectContext) -> list[dict[str, Any]]:
        """Files that are not as they were when the copy was made, with what changed in them."""
        folder = self._folder_of(context)
        pictures, target = folder / _PICTURES, self._target(folder)
        between = (str(context.base_commit), _picture(pictures, target))
        listed = _pictures_git(pictures, target, "diff-tree", "-r", "-z", "--numstat", "--no-renames", *between)
        found = []
        for entry in filter(None, listed.split("\0")[:MAX_CHANGES]):
            added, removed, name = entry.split("\t", 2)
            patch = "" if added == "-" else _pictures_git(
                pictures, target, "diff-tree", "-r", "-p", "--no-renames", "--no-ext-diff", "--no-textconv", *between,
                "--", f":(literal,top){name}",
            )
            found.append({
                "path": name, "additions": 0 if added == "-" else int(added),
                "deletions": 0 if removed == "-" else int(removed), "patch": patch,
            })
        return short_changes(found)

    def remove(self, session_id: str) -> None:
        _delete(self._folder(session_id))

    def remove_left_behind(self) -> None:
        """Those of a process that was stopped before it could note the conversation."""
        parent = project_copies_dir(self._project)
        for folder in parent.iterdir() if parent.is_dir() else ():
            if folder.is_dir() and time.time() - folder.stat().st_mtime > _LEFT_BEHIND_SECONDS:
                _delete(folder)

    def _folder(self, session_id: str) -> Path:
        if not session_id or not all(char.isalnum() or char in "-_" for char in session_id):
            raise ValueError("invalid session id")
        return project_copies_dir(self._project) / session_id

    def _folder_of(self, context: ProjectContext) -> Path:
        parent = project_copies_dir(self._project).resolve()
        return parent / context.execution_root.relative_to(parent).parts[0]

    @staticmethod
    def _target(folder: Path) -> Path:
        return next(path for path in folder.iterdir() if path.name != _PICTURES)

    def _repository(self) -> Path | None:
        found = subprocess.run(
            git_command(self._project, "rev-parse", "--show-toplevel"), capture_output=True, text=True, check=False,
            timeout=_GIT_SECONDS,
        ) if shutil.which("git") else None
        return Path(found.stdout.strip()).resolve() if found is not None and found.returncode == 0 else None


def _git(root: Path, *args: str, given: str | None = None, environment: Mapping[str, str] | None = None) -> str:
    result = subprocess.run(
        git_command(root, *args), capture_output=True, check=False, timeout=_GIT_SECONDS,
        input=None if given is None else os.fsencode(given), env={**os.environ, "LC_ALL": "C", **(environment or {})},
    )
    if result.returncode != 0:
        raise ProjectCopyError("failed", result.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed")
    return os.fsdecode(result.stdout)


def _pictures_git(pictures: Path, target: Path, *args: str) -> str:
    # Attributes in the copy may name filters; without the user's settings none of them stands for a program.
    apart = {"GIT_DIR": str(pictures), "GIT_WORK_TREE": str(target), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    result = subprocess.run(
        ["git", "-c", "core.bare=false", "-c", "core.quotepath=false", "-c", "core.fsmonitor=false", *args], cwd=target,
        capture_output=True, check=False, timeout=_GIT_SECONDS, env={**os.environ, "LC_ALL": "C", **apart},
    )
    if result.returncode != 0:
        raise ProjectCopyError("failed", result.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed")
    return result.stdout.decode("utf-8", "replace")


def _picture(pictures: Path, target: Path) -> str:
    """The files as they are now, without ignored ones."""
    _pictures_git(pictures, target, "add", "--all", ".")
    return _pictures_git(pictures, target, "write-tree").strip()


def _in_repository(top: Path) -> list[str]:
    """Tracked and new files; what Git ignores stays behind, and so do repositories inside this one."""
    try:
        listed = _git(top, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--deduplicate")
    except subprocess.TimeoutExpired as exc:
        raise ProjectCopyError("large", "listing the project's files took too long") from exc
    return [name for name in listed.split("\0") if name and not name.endswith("/")]


def _everything(root: Path) -> list[str]:
    def files(folder: str) -> Iterator[str]:
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    if entry.name != _PACKAGES:
                        yield from files(entry.path)
                else:
                    yield os.path.relpath(entry.path, root)

    found = []
    for name in files(str(root)):
        found.append(name)
        if len(found) > MAX_FILES:
            break
    return found


def _within_limits(source: Path, names: list[str]) -> None:
    size = 0
    for name in names if len(names) <= MAX_FILES else ():
        try:
            size += (source / name).lstat().st_size
        except OSError:
            continue  # deleted, and not committed yet
    if len(names) > MAX_FILES or size > MAX_BYTES:
        raise ProjectCopyError("large", f"more than {MAX_FILES} files or {MAX_BYTES // 1_000_000} MB")


def _copy(source: Path, target: Path, names: list[str]) -> None:
    for name in names:
        original, copy = source / name, target / name
        try:
            mode = original.lstat().st_mode
        except OSError:
            continue
        copy.parent.mkdir(parents=True, exist_ok=True)
        if stat.S_ISREG(mode) or stat.S_ISLNK(mode):
            shutil.copy2(original, copy, follow_symlinks=False)
        elif stat.S_ISDIR(mode):
            copy.mkdir(exist_ok=True)  # a submodule, empty as before it is fetched


def _put(root: Path, name: str, text: str | None) -> None:
    path = root / name
    # A link on the way could lead out of the copy.
    if Path(name).is_absolute() or ".." in Path(name).parts or not path.parent.resolve().is_relative_to(root.resolve()):
        return
    if path.is_symlink() or text is None:
        path.unlink(missing_ok=True)
    if text is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))


def _link_packages(source: Path, target: Path, names: list[str]) -> list[str]:
    """Installed npm packages, which are too many to copy: the sandbox lets commands read them there and not write.

    Not where a package is a link to a folder of the project, whose old files would be used instead of the copy's.
    """
    linked = []
    for name in names:
        folder = Path(name).parent / _PACKAGES
        packages, link = source / folder, target / folder
        if Path(name).name != "package.json" or os.path.lexists(link) or not packages.is_dir() or packages.is_symlink():
            continue
        entries = [*packages.iterdir(), *(entry for scope in packages.glob("@*") if scope.is_dir() for entry in scope.iterdir())]
        if all(not entry.is_symlink() or entry.resolve().is_relative_to(packages.resolve()) for entry in entries):
            link.symlink_to(packages, target_is_directory=True)
            linked.append(folder.as_posix())
    return linked


def _as_patterns(names: list[str]) -> str:
    return "".join(f"/{name}\n" for name in names)


def _give_repository(top: Path, target: Path, ignored: list[str]) -> None:
    def place(name: str) -> Path:
        return Path(_git(top, "rev-parse", "--path-format=absolute", "--git-path", name).rstrip("\n"))

    kind = _git(top, "rev-parse", "--show-object-format").strip()
    _git(target, "init", "-q", "--template=", f"--object-format={kind}")
    own = target / ".git"
    (own / "info").mkdir(exist_ok=True)
    (own / "objects" / "info").mkdir(parents=True, exist_ok=True)
    (own / "objects" / "info" / "alternates").write_text(f"{place('objects')}\n", encoding="utf-8")
    exclude = place("info/exclude")
    given = exclude.read_text(encoding="utf-8", errors="surrogateescape") if exclude.is_file() else ""
    (own / "info" / "exclude").write_text(f"{given}\n{_as_patterns(ignored)}", encoding="utf-8", errors="surrogateescape")
    for name in _FILE_SETTINGS:
        value = subprocess.run(
            git_command(top, "config", "--local", "--get", name), capture_output=True, text=True, check=False, timeout=_GIT_SECONDS,
        ).stdout.strip()
        if value:
            _git(target, "config", name, value)
    if (shallow := place("shallow")).is_file():
        shutil.copyfile(shallow, own / "shallow")
    refs = [line.split(" ") for line in _git(
        top, "for-each-ref", "--format=%(objectname) %(refname) %(symref)").splitlines()]
    _git(target, "update-ref", "--stdin", given="".join(f"create {name} {commit}\n" for commit, name, symbolic in refs if not symbolic))
    for _, name, symbolic in refs:
        if symbolic:
            _git(target, "symbolic-ref", name, symbolic)
    head = place("HEAD").read_text(encoding="utf-8").strip()
    if head.startswith("ref: "):
        _git(target, "symbolic-ref", "HEAD", head[len("ref: "):])
    else:
        _git(target, "update-ref", "--no-deref", "HEAD", head)
    # What is staged there is staged here.
    if (index := place("index")).is_file():
        shutil.copy2(index, own / "index")
        for shared in index.parent.glob("sharedindex.*"):
            shutil.copy2(shared, own / shared.name)


def _delete(folder: Path) -> None:
    def again(function, path, _error) -> None:
        """A command may have taken away the right to change a folder."""
        for closed in (Path(path).parent, Path(path)):
            if closed.is_relative_to(folder) and closed.is_dir() and not closed.is_symlink():
                closed.chmod(0o700)
        function(path)

    if not folder.is_dir():
        return
    try:
        shutil.rmtree(folder, onerror=again)
    except OSError:
        logger.warning("the copy %s was not removed", folder, exc_info=True)


__all__ = ["MAX_BYTES", "MAX_FILES", "ProjectCopies"]
