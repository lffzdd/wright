"""Reading a repository the agent can write to, without obeying it.

Git runs programs that a repository names: hooks, credential helpers,
``core.sshCommand``, filters, ``core.fsmonitor``. So the session's repository
is only asked for its branch, its references and one address. Everything else,
and the push itself, happens in an empty repository that Wright creates. It
borrows the objects, whose names are hashes of their content, and nothing more.
"""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from ...core.git import git_dir
from ...core.paths import wright_home
from ...domain.model.publication import PublicationError
from .process import Completed, find_program, run, trusted_path

_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_REMOTE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]*")
# The user's own settings that decide how Git signs in and connects.
_USER_KEYS = re.compile(r"(?i)(credential|http|ssh)\..*|core\.(sshcommand|askpass|gitproxy)")
_USER_VARIABLES = frozenset({"GIT_SSH", "GIT_SSH_COMMAND", "GIT_SSH_VARIANT", "GIT_ASKPASS", "GIT_SSL_CAINFO",
                             "GIT_SSL_CAPATH", "GIT_SSL_NO_VERIFY", "GIT_EXEC_PATH", "GIT_PROXY_COMMAND"})
_FIXED = (
    f"core.hooksPath={os.devnull}", "core.fsmonitor=false",
    # Side files of the borrowed objects could describe a different history.
    "core.commitGraph=false", "core.multiPackIndex=false", "pack.useBitmaps=false",
    # Git would otherwise start itself inside the lending repository.
    "core.alternateRefsCommand=true",
    "gc.auto=0", "maintenance.auto=false", "http.followRedirects=false",
)


@dataclass(frozen=True)
class RemoteSetting:
    url: str
    push_url: str


class SessionRepository:
    """The untrusted side: what the session's repository says about itself."""

    def __init__(self, cwd: Path, roots: tuple[Path, ...], environ: dict[str, str]) -> None:
        self.roots = tuple(root.resolve() for root in roots)
        self.path = trusted_path(environ, self.roots)
        self.environ = environ
        git = find_program("git", self.path, self.roots)
        if git is None:
            raise PublicationError("Git was not found outside the directories this session can change")
        self.git = git
        found = git_dir(cwd)
        if found is None or not (found / "HEAD").is_file():
            raise PublicationError("The working directory is not in a Git repository")
        self.directory = found.resolve()
        common = self.directory
        if (self.directory / "commondir").is_file():
            common = (self.directory / (self.directory / "commondir").read_text(encoding="utf-8").strip()).resolve()
        self.common = common
        for place in (self.directory, self.common):
            if not any(place.is_relative_to(root) for root in self.roots):
                raise PublicationError(
                    f"The Git data of this checkout is in {place}, which this session may not use. "
                    "Ask the user to authorize that directory or to push from their own terminal"
                )
        self.objects = self._checked_objects()

    def belongs_to(self, project_root: Path) -> bool:
        """Whether this is the project's own repository, not one nested in it.

        Commands may write a nested repository's settings; the project's own are
        protected, so only there does ``origin`` name what the user set.
        """
        for folder in (project_root.resolve(), *project_root.resolve().parents):
            found = folder / ".git"
            if found.is_symlink() or found.exists():
                return found.is_dir() and not found.is_symlink() and found == self.common
        return False

    def _checked_objects(self) -> Path:
        """Objects must live here: a link could lend files the session cannot read."""
        objects = self.common / "objects"
        places = [objects, objects / "info", objects / "pack"]
        try:
            linked = any(place.is_symlink() for place in places) or any(
                entry.is_symlink() for place in places if place.is_dir() for entry in os.scandir(place)
            )
            lent = any((objects / "info" / name).exists() for name in ("alternates", "http-alternates"))
        except OSError as exc:
            raise PublicationError("The repository's objects could not be read") from exc
        if linked or lent or not objects.is_dir() or "\n" in str(objects):
            raise PublicationError(
                "This repository takes objects from another place, so Wright does not push it. "
                "The user can push from their own terminal"
            )
        return objects

    def _read(self, *args: str) -> Completed:
        env = {
            **_without_git(self.environ), "PATH": self.path, "GIT_OPTIONAL_LOCKS": "0",
            "GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "none",
        }
        overrides = [item for value in _FIXED for item in ("-c", value)]
        return run([self.git, *overrides, f"--git-dir={self.directory}", *args], env=env, cwd=self.common)

    def branch(self) -> tuple[str, str]:
        """The checked-out branch and its commit."""
        name = self._read("symbolic-ref", "--quiet", "HEAD").out.strip()
        if not name.startswith("refs/heads/"):
            raise PublicationError("HEAD is detached; switch to a branch first")
        if not name.isprintable() or self._read("check-ref-format", name).code:
            raise PublicationError("The current branch has a name that Git does not allow")
        commit = self._read("rev-parse", "--verify", "--quiet", "--end-of-options", name).out.strip()
        if not _SHA.fullmatch(commit):
            raise PublicationError("The current branch has no commits yet")
        return name.removeprefix("refs/heads/"), commit

    def remote(self, name: str) -> RemoteSetting:
        """The addresses in the repository's own file, before any rewriting."""
        if not _REMOTE.fullmatch(name) or ".." in name:
            raise PublicationError(f"{name!r} is not a remote name; pass a name such as origin, not an address")
        config = self.common / "config"
        if not config.resolve().is_relative_to(self.common):
            raise PublicationError("The repository's configuration is a link to another place, so Wright does not read it")
        found: dict[str, list[str]] = {}
        for key in ("url", "pushurl"):
            result = self._read("config", "--file", str(config), "--no-includes", "--null", "--get-all", f"remote.{name}.{key}")
            found[key] = [value for value in result.out.split("\0") if value]
        if not found["url"] and not found["pushurl"]:
            raise PublicationError(f"The repository has no remote named {name}")
        if len(found["url"]) > 1 or len(found["pushurl"]) > 1:
            raise PublicationError(f"The remote {name} has several addresses; Wright pushes to one only")
        push_url = "".join(found["pushurl"])
        return RemoteSetting("".join(found["url"]) or push_url, push_url)

    def recorded(self, remote: str) -> dict[str, str]:
        """Branches of ``remote`` as last fetched. Only a claim: the session can edit these."""
        prefix = f"refs/remotes/{remote}/"
        lines = self._read("for-each-ref", "--format=%(objectname) %(refname)", prefix).out.splitlines()
        pairs = (line.split(" ", 1) for line in lines if " " in line)
        return {ref.removeprefix(prefix): sha for sha, ref in pairs
                if _SHA.fullmatch(sha) and ref.startswith(prefix) and ref != prefix + "HEAD"}

    def user_settings(self) -> list[tuple[str, str]]:
        """The user's and system's Git settings, as they apply in this folder.

        Read here because ``includeIf "gitdir:"`` depends on the folder. Values
        from the repository's own files are dropped by their scope.
        """
        env = {**{key: value for key, value in self.environ.items() if key not in _LOCATION}, "PATH": self.path}
        result = run([self.git, f"--git-dir={self.directory}", "config", "--includes", "--show-scope", "--null", "--list"],
                     env=env, cwd=self.common)
        if result.code:
            raise PublicationError("Git could not read its configuration")
        fields = result.out.split("\0")
        settings = []
        for scope, entry in zip(fields[::2], fields[1::2], strict=False):
            key, separator, value = entry.partition("\n")
            if scope not in {"local", "worktree"}:
                settings.append((key, value if separator else "true"))
        return settings

    @contextmanager
    def clean_copy(self, *, commit: str) -> Iterator[CleanRepository]:
        """An empty repository that can see this one's objects and nothing else of it."""
        base = wright_home() / "publishing"
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=base, ignore_cleanup_errors=True) as folder:
            clean = CleanRepository(self, Path(folder).resolve() / "repo.git")
            clean.create("sha256" if len(commit) == 64 else "sha1")
            yield clean


_LOCATION = frozenset({"GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                       "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_CONFIG"})


def _without_git(environ: dict[str, str]) -> dict[str, str]:
    return {key: value for key, value in environ.items() if not key.startswith("GIT_") or key in _USER_VARIABLES}


class CleanRepository:
    """The trusted side: Wright's own temporary repository, used for reading history and pushing."""

    def __init__(self, source: SessionRepository, path: Path) -> None:
        self.source = source
        self.path = path
        self._resolved = 0
        settings = source.user_settings()
        self._connection = [(key, value) for key, value in settings if _USER_KEYS.fullmatch(key)]
        self._rewrites = [(key, value) for key, value in settings if key.lower().startswith("url.")]

    def git(self, *args: str, stdin: str = "", timeout: float = 60, cancelled: Callable[[], bool] = lambda: False,
            settings: list[tuple[str, str]] | None = None) -> Completed:
        env = {
            **_without_git(self.source.environ), "PATH": self.source.path,
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_ALLOW_PROTOCOL": "https:ssh", "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never",
            "GIT_NO_REPLACE_OBJECTS": "1", "LC_ALL": "C",
        }
        # The user's settings travel in the environment: they can hold secrets, which argv would show.
        entries = [*(self._connection if settings is None else settings), *(tuple(item.split("=", 1)) for item in _FIXED)]
        env["GIT_CONFIG_COUNT"] = str(len(entries))
        for index, (key, value) in enumerate(entries):
            env[f"GIT_CONFIG_KEY_{index}"], env[f"GIT_CONFIG_VALUE_{index}"] = key, value
        return run([self.source.git, f"--git-dir={self.path}", *args], env=env, cwd=self.path.parent, stdin=stdin,
                   timeout=timeout, cancelled=cancelled)

    def create(self, object_format: str) -> None:
        made = run([self.source.git, "init", "--quiet", "--bare", "--template=", f"--object-format={object_format}", str(self.path)],
                   env={**_without_git(self.source.environ), "PATH": self.source.path,
                        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}, cwd=self.path.parent)
        if made.code:
            raise PublicationError("Git could not prepare a temporary repository")
        (self.path / "objects" / "info").mkdir(parents=True, exist_ok=True)
        (self.path / "objects" / "info" / "alternates").write_text(f"{self.source.objects}\n", encoding="utf-8")
        shallow = self.source.common / "shallow"
        if shallow.is_file():
            lines = shallow.read_text(encoding="utf-8", errors="replace").split()
            (self.path / "shallow").write_text("".join(f"{line}\n" for line in lines if _SHA.fullmatch(line)), encoding="utf-8")

    def push_address(self, remote: RemoteSetting) -> str:
        """Where a push to ``remote`` really goes, with the user's own ``url.*`` rewriting applied.

        Later commands get the result as a plain address and no rewriting at all.
        """
        self._resolved += 1
        name = f"wright-{self._resolved}"
        for key, value in (("url", remote.url), ("pushurl", remote.push_url)):
            if value.startswith("-"):
                raise PublicationError("The remote address contains characters that are not allowed")
            if value:
                self.git("config", f"remote.{name}.{key}", value)
        found = self.git("remote", "get-url", "--push", "--all", name, settings=self._rewrites)
        addresses = found.out.splitlines()
        if found.code or len(addresses) != 1:
            raise PublicationError("Git could not tell which address the remote stands for")
        return addresses[0]

    def has(self, commit: str) -> bool:
        return self.git("cat-file", "-e", f"{commit}^{{commit}}").code == 0

    def contains(self, commit: str, ancestor: str) -> bool:
        return self.git("merge-base", "--is-ancestor", ancestor, commit).code == 0

    def new_commits(self, commit: str, known: Iterable[str]) -> list[str]:
        """Commits of ``commit`` that none of ``known`` has, newest first."""
        if not self.has(commit):
            raise PublicationError("The commit to publish is missing from the repository")
        wanted = "\n".join([commit, *(f"^{sha}" for sha in dict.fromkeys(known))]) + "\n"
        found = self.git("rev-list", "--topo-order", "--ignore-missing", "--stdin", stdin=wanted)
        if found.code:
            raise PublicationError("The commits to publish could not be listed; the repository may be incomplete")
        return found.out.split()

    def subjects(self, commits: list[str]) -> list[str]:
        if not commits:
            return []
        found = self.git("log", "--no-walk=unsorted", "--stdin", "-z", "--format=%s", stdin="\n".join(commits) + "\n")
        subjects = found.out.split("\0")[:len(commits)]
        if found.code or len(subjects) != len(commits):
            raise PublicationError("The commits to publish could not be read")
        return subjects


__all__ = ["CleanRepository", "RemoteSetting", "SessionRepository"]
