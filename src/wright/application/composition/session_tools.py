"""The tools of one session: its blocks, and what its MCP servers offer now."""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from ...domain.gateway.works import IWorks
from ...domain.model.agent.profile import AgentProfile
from ...domain.model.blocks import (
    AGENTS,
    BLOCK_IDS,
    COMMANDS,
    EDITING,
    INSTRUCTIONS,
    KNOWLEDGE,
    MCP,
    MEMORY,
    PLAN,
    PROJECT,
    block_of,
    expand,
)
from ...domain.model.mcp import MCP_TOOL_PREFIX, mcp_server_of
from ...domain.model.session import Session
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_names import (
    FILE_SAFE_TOOLS,
    GENERATE_IMAGE,
    KNOWLEDGE_SEARCH,
    NOTEBOOK_EDIT,
    SPAWN_AGENT,
    UPDATE_PLAN,
)
from ...domain.model.tool_runtime import ToolRuntime
from ...domain.model.work import DEFAULT_WORK, Work, WorkError, from_snapshot
from ...infrastructure.tools.block_tools import Decision, suggest_blocks_tool
from ...infrastructure.tools.knowledge import knowledge_tool_for
from ...infrastructure.tools.mcp_client import McpManager
from ...infrastructure.tools.work_tools import (
    suggest_instructions_tool,
    suggest_preset_tool,
)
from ..agent import prepare_model_tools, shell_searches
from ..agent.components import PreparedTools
from ..agent.subagent import with_agents
from ..session_runtime.interaction import ADD, SKIP, RoutedPrompter
from ..workspace.modes import ceiling_for
from .block_costs import RenderPrompt, describe_blocks, name_instructions, needs_of
from .work_agents import (
    WorkAgents,
    default_instructions,
    name_of,
    told,
    weigh_instructions,
    works_of,
)


def tools_of(tools: Sequence[Tool], blocks: Collection[str], work: Work | None = None) -> list[Tool]:
    """The tools that are there with these blocks.

    ``work``: it can be kept to some of the documents and of the MCP servers.
    """
    kept = [tool for tool in of_servers(tools, work) if not (owner := block_of(tool.name)) or owner in blocks]
    if EDITING not in blocks:
        kept = [tool for tool in kept if tool.name != NOTEBOOK_EDIT]
    if all(
        tool.name in _SHORT or (tool.name == GENERATE_IMAGE and not tool.stub_to_model)
        for tool in kept if tool.defer_to_model
    ):
        # None is worth the tools for looking it up: without a model the one only says how to choose one,
        # and the others are shorter than they are.
        kept = _at_hand([tool for tool in kept if tool.name != GENERATE_IMAGE], _SHORT)
    if work is not None:
        kept = [knowledge_tool_for(tool, work.knowledge) if tool.name == KNOWLEDGE_SEARCH else tool for tool in kept]
    return kept


def of_servers(tools: Sequence[Tool], work: Work | None) -> list[Tool]:
    """Without the tools of MCP servers that the work does not have."""
    if work is None or not work.servers:
        return list(tools)
    return [tool for tool in tools if block_of(tool.name) != MCP or server_of(tool) in work.servers]


def server_of(tool: Tool) -> str:
    return tool.server or mcp_server_of(tool.name) or ""


# Shorter than the tools for looking them up.
_SHORT = frozenset({UPDATE_PLAN, "shell_output", "shell_kill"})


def _at_hand(tools: Sequence[Tool], names: Collection[str]) -> list[Tool]:
    """With these sent in full, not only named among those to look up."""
    return [replace(tool, defer_to_model=False) if tool.name in names else tool for tool in tools]


def leaves_files_alone(tools: Sequence[Tool], blocks: Collection[str], manager: McpManager) -> bool:
    """Whether an agent with these cannot change the files it works among, so it need not wait for its directory.

    Its MCP servers count by what they are and not by their tools, which may still be on their way.
    Subagents have tools of their own, so whoever starts some waits.
    """
    own = [tool for tool in tools if block_of(tool.name) != MCP]
    return (
        AGENTS not in blocks and all(tool.name in FILE_SAFE_TOOLS for tool in own)
        and not (MCP in blocks and manager.may_change_files())
    )


def prepare_blocks(
    session: Any, tools: Sequence[Tool], blocks: Collection[str], work: Work | None = None,
    fitted: Sequence[Work] = (), instructions: str = "",
) -> PreparedTools:
    """``instructions``: those of the default, for an agent without a work."""
    profile = AgentProfile(
        "root", allow_interaction=True, allow_background_tasks=COMMANDS in blocks, allow_delegation=True,
        work_name=name_of(work),
        work_instructions=told(work, fitted if AGENTS in blocks else (), instructions, INSTRUCTIONS in blocks),
    )
    prepared = prepare_model_tools(session, tools_of(tools, blocks, work), profile)
    return replace(prepared, memory=MEMORY in blocks, project=PROJECT in blocks)


# What the servers of a project offered last in this process, to weigh them without a session.
_seen: dict[Path, tuple[Tool, ...]] = {}


def seen_mcp_tools(project_root: Path | None) -> tuple[Tool, ...]:
    return _seen.get(project_root, ()) if project_root is not None else next(reversed(_seen.values()), ())


class SessionTools:
    """Offers the agent a new tool list when the session's blocks or its MCP servers' tools change.

    A new list changes ``tools`` in the request, and so costs the provider's prompt cache once.
    Schemas of MCP tools are deferred.
    """

    def __init__(
        self, manager: McpManager, session: Session, *, base: list[Tool], tools: list[Tool],
        slot: int, disabled: Collection[str], blocks: Sequence[str] = ("all",), works: IWorks | None = None,
        agents: WorkAgents | None = None, suggests: bool = False, prompter: RoutedPrompter | None = None,
    ) -> None:
        """``suggests``: somebody can put on a block that the agent says it lacks. ``prompter`` asks them."""
        self.manager = manager
        self._session = session
        self._everything = (list(base), list(tools))
        # ``base`` is the very list subagents and scheduled runs start from.
        self._offered = (base, tools)
        self._slot = slot
        self._disabled = frozenset(disabled)
        self._default = expand(blocks)
        self.works = works
        self._work = self._current_work()
        self._instructions = default_instructions(works)
        self._agents = agents
        self._suggests = suggests
        self._prompter = prompter
        # The user put a block on that the agent offered in this turn.
        self._taken = False
        # Waits for the directory that this turn went without. False when it was stopped meanwhile.
        self._claim: Callable[[], bool] = lambda: False
        # A turn that starts by itself must not wait for somebody to decide.
        self.nobody_there = False
        self._fitted: tuple[Work, ...] = ()
        self._callable: tuple[Work, ...] = ()
        self._fit_works()
        self._render: RenderPrompt = lambda prepared: ""
        self._lookup: Callable[[], str] = str
        self._active: frozenset[str] = frozenset()
        # In a turn that runs beside others in the directory.
        self._beside = False
        self._shell_searches = shell_searches(session)
        # Once it is, it stays: each change of the list costs the prompt cache.
        self._plan_at_hand = ceiling_for(session) == "plan" or session.plan_manager.status not in {"empty", "completed"}
        self.prepared = self._assemble()

    @staticmethod
    def deferred(tools: Sequence[Tool]) -> list[Tool]:
        return [replace(tool, defer_to_model=True) for tool in tools]

    @property
    def every_base_tool(self) -> list[Tool]:
        """What a scheduled run can draw on when it is done by a work with blocks of its own."""
        return list(self._everything[0])

    @property
    def blocks(self) -> tuple[str, ...]:
        """The session's own set, or what it has without one."""
        return self._usual if self._session.blocks is None else expand(self._session.blocks)

    @property
    def _usual(self) -> tuple[str, ...]:
        """The set of its work, or the one from the settings it was opened with."""
        work = self._work
        return self._default if work is None or work.blocks is None else work.blocks

    def next_blocks(self) -> tuple[str, ...]:
        """What the next turn has, also after its work was changed at the workbench."""
        own, work = self._session.blocks, self._current_work()
        if own is not None:
            return expand(own)
        return self._default if work is None or work.blocks is None else work.blocks

    def _current_work(self) -> Work | None:
        """The work as it is now, so what is changed at the workbench shows with the next message.

        One that is tried out before it is saved stays as it was given; one that was deleted since goes on as the conversation last saw it.
        """
        kept = self._session.work
        if kept is None:
            return None
        if self.works is not None and not kept.get("draft"):
            try:
                work = self.works.get(str(kept.get("id") or ""))
                self._session.work = work.snapshot()
                return work
            except WorkError:
                pass
        return from_snapshot(kept)

    def go_beside(self, claim: Callable[[], bool] = lambda: False) -> bool:
        """Whether the next turn can run beside others in the directory.

        It then keeps to that until ``turn_ended``, or until the user puts on a block that can change files:
        ``claim`` waits for the directory then.
        """
        self._claim = claim
        self._beside = leaves_files_alone(self.prepared.tools, self._active, self.manager)
        return self._beside

    def turn_ended(self) -> None:
        self._beside = self._taken = False

    def _decide(self, blocks: list[str], runtime: ToolRuntime) -> Decision | None:
        """Ask the user whether to put these on, and have them from the next request on."""
        if self._prompter is None or not self._prompter.attended or self.nobody_there:
            return None
        answer = self._prompter.offer_blocks(
            blocks, runtime.tool_call_id, lambda: runtime.is_cancelled() or runtime.user_message_waiting(),
        )
        if answer == ADD:
            now = self.next_blocks()
            # The user may have put them into the preset instead.
            if not {*blocks} <= {*now}:
                self._session.blocks = list(expand([*now, *blocks]))
            self._taken = True
            return Decision(added=True)
        if answer is None:
            # Nobody answers once the program closes: then it stays open for later.
            return Decision(message=True) if runtime.user_message_waiting() else None
        return Decision(words="" if answer == SKIP else answer)

    def _can_take(self) -> bool:
        """Whether what the user put on can come in now: a turn beside others waits for the directory first."""
        self._taken = False
        self._work = self._current_work()
        wanted = self._wanted()
        if self._beside and not leaves_files_alone(tools_of(self._everything[1], wanted, self._work), wanted, self.manager):
            if not self._claim():
                return False
            self._beside = False
        self._session.note_blocks(self.next_blocks())
        return True

    def changed(self, *, new_turn: bool = False) -> PreparedTools | None:
        """``new_turn``: other blocks are taken up too. They stay the same within a turn, unless the user takes an offered one."""
        if self._taken and self._can_take():
            new_turn = True
        elif self._beside:
            # It did not wait for the directory, so nothing may come in that has to.
            new_turn = False
            if MCP in self._active and self.manager.may_change_files():
                return None
        fresh = self.manager.changed_tools()
        if fresh is not None:
            current = [tool for tool in self.deferred(fresh) if tool.name not in self._disabled]
            for tools in self._everything:
                kept = [tool for tool in tools if not tool.name.startswith(MCP_TOOL_PREFIX)]
                # The same place as at the start, so the rest of the list keeps its order.
                tools[:] = [*kept[:self._slot], *current, *kept[self._slot:]]
        before = self._work
        if new_turn:
            self._work = self._current_work()
        same = self._work == before
        if new_turn and self._instructions != (now := default_instructions(self.works)):
            self._instructions = now
            same = same and self._work is not None
        if new_turn and self._fit_works():
            same = False
        if new_turn and shell_searches(self._session) != self._shell_searches:
            # The user moved the commands in or out of the sandbox.
            self._shell_searches = not self._shell_searches
            same = False
        if new_turn and not self._plan_at_hand and ceiling_for(self._session) == "plan":
            self._plan_at_hand = True
            same = False
        if fresh is None and not (new_turn and not (same and self._wanted() == self._active)):
            return None
        self.prepared = self._assemble(self._wanted() if new_turn else self._active)
        return self.prepared

    def _fit_works(self) -> bool:
        """Name the works it can call on in ``spawn_agent``. Says whether they are others than before."""
        if self._agents is None:
            return False
        fitted = works_of(self.works, self._fitted_ids())
        called = tuple(work for work in works_of(self.works, self._session.called_works) if work not in fitted)
        if (fitted, called) == (self._fitted, self._callable[len(self._fitted):]):
            return False
        self._fitted, self._callable = fitted, (*fitted, *called)
        self._agents.fit(self._callable, lambda work: tools_of(
            self._everything[0], self._default if work.blocks is None else work.blocks, work,
        ))
        tools = self._everything[1]
        tools[:] = [with_agents(tool, self._agents, self._offered[0]) if tool.name == SPAWN_AGENT else tool for tool in tools]
        return True

    def _fitted_ids(self) -> Sequence[str]:
        if self._work is None:
            return ()
        return self._work.works if self._session.works is None else self._session.works

    def call_on(self, work_ids: Sequence[str]) -> dict[str, str]:
        """The user named these: they can be started from the next request on. Gives the names of those that are there."""
        found = works_of(self.works, work_ids) if self._agents is not None else ()
        if not found:
            return {}
        session = self._session
        fitted = self._fitted_ids()
        session.called_works += [work.id for work in found if work.id not in {*fitted, *session.called_works}]
        if AGENTS not in (now := self.next_blocks()):
            session.blocks = list(expand([*now, AGENTS]))
        # Also in the middle of a turn.
        self._taken = True
        return {work.id: work.name for work in found}

    def choose_works(self, work_ids: Sequence[str]) -> None:
        """Those it can call on from the next turn on, for this conversation only."""
        session, usual = self._session, self._work.works if self._work is not None else ()
        session.called_works = [item for item in session.called_works if item in work_ids]
        own = [item for item in dict.fromkeys(work_ids) if item not in session.called_works]
        session.works = None if set(own) == set(usual) else own

    def _wanted(self) -> frozenset[str]:
        # A plan is what Plan mode is for.
        return frozenset((*self.blocks, PLAN) if ceiling_for(self._session) == "plan" else self.blocks)

    def _assemble(self, blocks: frozenset[str] | None = None) -> PreparedTools:
        self._active = self._wanted() if blocks is None else blocks
        self._session.project_instructions = PROJECT in self._active
        if connected := tuple(tool for tool in self._everything[0] if block_of(tool.name) == MCP):
            _seen.pop(self._session.project_root, None)
            _seen[self._session.project_root] = connected
        for everything, offered in zip(self._everything, self._offered, strict=True):
            offered[:] = tools_of(everything, self._active, self._work)
        tools = _at_hand(self._everything[1], {UPDATE_PLAN}) if self._plan_at_hand else self._everything[1]
        if self._suggests and (offer := suggest_blocks_tool(self._missing(), self._decide)):
            tools = [*tools, offer]
        # What is to hold for the default from now on goes into memory.
        if self._suggests and name_of(self._work) and INSTRUCTIONS in self._active:
            tools = [*tools, suggest_instructions_tool(self._told)]
        # Alone it is not worth the tools for looking it up.
        if self._suggests and any(tool.defer_to_model for tool in tools_of(tools, self._active, self._work)):
            tools = [*tools, suggest_preset_tool]
        return prepare_blocks(self._session, tools, self._active, self._work, self._fitted, self._instructions)

    def _told(self) -> tuple[str, str]:
        return (self._work.id, self._work.instructions) if self._work is not None else ("", "")

    def _unasked(self) -> set[str]:
        """Off until someone asks for it, so going without it is still having everything."""
        return {KNOWLEDGE} - {*self._default, *self.blocks}

    def _missing(self) -> list[str]:
        """The blocks that could be on and are not."""
        off = set(BLOCK_IDS) - self._active - self._unasked()
        return [name for name in BLOCK_IDS if name in off and not needs_of(name, self._everything[1])]

    def describe_with(self, render: RenderPrompt, lookup: Callable[[], str] = str) -> None:
        """``lookup``: how the model in use loads rarely used tools."""
        self._render, self._lookup = render, lookup

    def describe(self) -> dict[str, Any]:
        """The blocks with what each costs, and which are on."""
        view = describe_blocks(
            of_servers(self._everything[1], self._work), self._render, self.blocks, prepare=prepare_blocks, left_out=self._unasked(),
            lookup=self._lookup(),
        )
        name_instructions(view, self._session.workspace_dir)
        weigh_instructions(view, self._work or Work(id=DEFAULT_WORK, name="", instructions=self._instructions))
        return {
            **view, "own": self._session.blocks is not None,
            # With those that are not set up yet, which ``on`` leaves out.
            "chosen": list(self.blocks), "usual": list(self._usual),
            "works": [*self._fitted_ids(), *self._session.called_works],
        }

    def unavailable(self) -> list[tuple[str, str]]:
        if MCP not in self._active:
            return []
        wanted = self._work.servers if self._work is not None else ()
        return [
            (row["name"], row["status"]) for row in self.manager.servers()
            if (row["status"] in {"connecting", "failed", "auth_required"} or row["reason"] == "unasked")
            and row["name"] not in self._session.disabled_mcp_servers
            and (not wanted or row["name"] in wanted)
        ]


__all__ = ["SessionTools", "leaves_files_alone", "prepare_blocks", "seen_mcp_tools", "server_of", "tools_of"]
