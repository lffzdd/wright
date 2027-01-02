"""The blocks as the settings choose them, and what each would cost, without a session."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from ...common.errors import coded
from ...domain.model.blocks import (
    BLOCK_IDS,
    BLOCKS,
    INSTRUCTIONS,
    KNOWLEDGE,
    MCP,
    PRESETS,
    RETIRED,
    SKILLS,
    BlockPlace,
    block,
    block_of,
    compact,
    expand,
    from_stored,
)
from ...domain.model.llm.catalog import ModelRouteError
from ...domain.model.llm.lookup_support import tool_lookup_way
from ...domain.model.llm.providers import ProviderConfigError
from ...domain.model.settings import (
    SETTING_SPECS,
    SettingScope,
    SettingsError,
    WrightSettings,
)
from ...domain.model.skills import SKILL_LOADER_NAME, SkillMeta
from ...domain.model.tool_definition import Tool
from ...domain.model.work import DEFAULT_WORK, Work
from ...domain.prompt import work_section
from ...infrastructure.storage.project_instructions import ProjectInstructions
from ...infrastructure.tools.knowledge.search import build_knowledge_tools
from ...utils.token_counter import estimate_tokens
from ..agent import build_agent_tools
from ..agent.components import PreparedTools
from ..agent.system_prompt import describe_environment, render_system_prompt
from ..memory.prompt import build_memory_instructions
from ..skills import catalog_section
from .block_costs import RenderPrompt, describe_blocks, name_instructions, prompt_of
from .images import image_tool
from .session_tools import (
    SessionTools,
    prepare_blocks,
    seen_mcp_tools,
    server_of,
    tools_of,
)
from .settings import (
    mcp_config_service,
    model_directory,
    settings_service,
    skill_switches,
)
from .toolset import has_browser, main_agent_tools, shared_tools, why_off
from .work_agents import default_instructions, weigh_instructions
from .works import layout_view, stored_layout, work_layouts, works_store

_DEFAULT_ON = {spec.key: spec.default for spec in SETTING_SPECS}


def chosen_blocks(settings: WrightSettings, *, with_knowledge: bool = False) -> tuple[str, ...]:
    """The blocks a new session gets: those of the setting whose own switch is on as well."""
    return tuple(
        name for name in from_stored(settings.tools.blocks)
        if not block(name).switch or settings.value(block(name).switch) or (name == KNOWLEDGE and with_knowledge)
    )


def _model_and_lookup(settings: WrightSettings, wanted: str) -> tuple[str, str]:
    """A model, or else the one of the settings, and how it loads rarely used tools. It may still need its key."""
    try:
        router = model_directory().router(settings.llm)
        provider, model = router.resolve(wanted or settings.llm.model)
    except (ModelRouteError, ProviderConfigError):
        return "", ""
    protocol = router.protocol(provider, router.state(provider).credential, model)
    return model, tool_lookup_way(provider.base_url, model, protocol)


class _MemoryText:
    """What a request says about memory and holds of its tools. No memory is opened to weigh it."""

    def __init__(self, settings: WrightSettings) -> None:
        self.auto_extract = settings.memory.auto_extract

    def instructions(self) -> str:
        return build_memory_instructions(saved_afterwards=self.auto_extract)


class BlockSettings:
    """The board of the settings page."""

    def __init__(self, project_root: Path | None, model: str = "") -> None:
        self._root = project_root
        # Whose costs they are; without one that of the settings.
        self._model = model
        self._service = settings_service(project_root)

    def describe(self) -> dict[str, Any]:
        settings = self._service.load()
        chosen = chosen_blocks(settings)
        skills = skill_switches(self._root)
        metas = list(skills.list_metas())
        model, lookup = _model_and_lookup(settings, self._model)
        render = self._render(metas, lookup, _MemoryText(settings))

        def weigh(of: WrightSettings) -> dict[str, Any]:
            return describe_blocks(self._tools(of, skills), render, chosen, prepare=prepare_blocks, left_out=_never_on(settings), lookup=lookup)

        view = weigh(settings)
        if settings.tools.disabled:
            _add_switched_off(view, weigh(_all_tools(settings)), settings.tools.disabled)
        name_instructions(view, self._root)
        weigh_instructions(view, _default())
        servers = self._has_servers()
        for row in view["blocks"]:
            if row["id"] == SKILLS:
                row["parts"] = {meta.id: estimate_tokens(f"- {meta.id}: {meta.description}") for meta in metas}
            if row["id"] == MCP:
                row["parts"] = _by_server(row["tools"], seen_mcp_tools(self._root))
            row["locked"] = self._locked(row["switch"])
            if row["id"] == "browser" and not has_browser("coding"):
                row["needs"] = "system"
            if row["id"] == MCP and servers and row["needs"] == "server":
                # What they cost shows once a session has connected them.
                row.update(needs="", unmeasured=True)
                if MCP in chosen:
                    view["on"] = [name for name in chosen if name in {*view["on"], MCP}]
        return {
            **view,
            # Empty when it is not known. Rarely used tools count in full then.
            "model": model,
            # Where the workbench shows each, for the default. A preset has an arrangement of its own.
            **layout_view(settings.tools.block_layout),
            "source": settings.sources.get("tools.blocks", "default"),
            "locked": self._locked("tools.blocks"),
            "tools_locked": self._locked("tools.disabled"),
        }

    def _render(self, metas: Sequence[SkillMeta], lookup: str, memory: _MemoryText) -> RenderPrompt:
        """The system prompt a new session would get with these tools."""
        environment = describe_environment(self._root or Path.home())
        instructions = ProjectInstructions()(self._root) if self._root is not None else ""

        def render(prepared: PreparedTools) -> str:
            loads = metas and any(tool.name == SKILL_LOADER_NAME for tool in prepared.tools)
            return render_system_prompt(
                prepared, memory if prepared.memory else None, environment=environment,
                skill_catalog=catalog_section(metas) if loads else "",
                project_instructions=instructions,
                lookup=bool(lookup),
            )

        return render

    def prompt(self, block_id: str) -> dict[str, Any]:
        """What the system prompt says because of a block, word for word."""
        if block_id not in {*BLOCK_IDS, "basic"}:
            raise coded(SettingsError(f"unknown block: {block_id}"), "error.block_unknown", name=block_id)
        if block_id == INSTRUCTIONS:
            return {"id": block_id, "text": work_section("", _default().instructions)}
        settings = self._service.load()
        skills = skill_switches(self._root)
        render = self._render(list(skills.list_metas()), _model_and_lookup(settings, self._model)[1], _MemoryText(settings))
        return {"id": block_id, "text": prompt_of(block_id, self._tools(settings, skills), render, prepare=prepare_blocks)}

    def choose(self, scope: SettingScope, wanted: Sequence[str] | None) -> dict[str, Any]:
        """Use these blocks, given by id or as a preset. None goes back to what applies without this file."""
        if wanted is None:
            self._service.update(scope, "tools.blocks", None)
            return self.describe()
        if unknown := [name for name in wanted if name not in {*BLOCK_IDS, *PRESETS, *RETIRED}]:
            raise coded(SettingsError(f"unknown block: {unknown[0]}"), "error.block_unknown", name=unknown[0])
        settings = self._service.load()
        for name in expand(wanted):
            switch = block(name).switch
            # A preset leaves alone what is off unless asked for, such as the knowledge base.
            if switch and not settings.value(switch) and (name in wanted or _DEFAULT_ON[switch]):
                if self._locked(switch):
                    raise coded(
                        SettingsError(f"{switch} is turned off by {self._locked(switch)}"), "error.block_locked",
                        name=self._locked(switch),
                    )
                if scope == "project":
                    # The switch is for all projects. The others stay without the block.
                    everywhere = chosen_blocks(settings_service(None).load())
                    self._service.update("user", "tools.blocks", list(compact(everywhere)))
                self._service.update("user", switch, True)
        before = self.describe()
        waiting = {row["id"] for row in before["blocks"] if row["needs"]} | _never_on(self._service.load())
        waiting -= set(wanted)
        ids = expand(wanted)
        # The board does not show what is not set up yet, so its absence there says nothing.
        if len(wanted) != 1 or wanted[0] not in PRESETS:
            ids += tuple(name for name in from_stored(settings.tools.blocks) if name in waiting and name not in ids)
        self._service.update(scope, "tools.blocks", list(compact(ids, unusable=waiting)))
        return self.describe()

    def arrange(self, columns: Sequence[Sequence[BlockPlace]] | None) -> dict[str, Any]:
        """Show the blocks of the default in these places, in every project. None goes back to how they come."""
        stored = None if columns is None else list(stored_layout(columns))
        work_layouts().keep_start(self._service.load().tools.block_layout)
        self._service.update("user", "tools.block_layout", stored)
        return self.describe()

    def switch_tools(self, names: Collection[str], on: bool) -> dict[str, Any]:
        """Turn single tools on or off, for all projects."""
        off = [name for name in self._service.load().tools.disabled if name not in names]
        if not on:
            off += names
        self._service.update("user", "tools.disabled", off)
        return self.describe()

    def tool(self, name: str) -> dict[str, Any]:
        """What the model is told about a tool, word for word."""
        settings = self._service.load()
        there = {*chosen_blocks(settings), block_of(name)}
        tools = tools_of(self._tools(_all_tools(settings), skill_switches(self._root)), there)
        found = next((tool for tool in tools if tool.name == name), None)
        if found is None:
            raise coded(SettingsError(f"unknown tool: {name}"), "error.no_such_tool", name=name)
        return {
            "name": name, "description": found.description, "parameters": found.parameters, "on_demand": found.defer_to_model,
        }

    def _tools(self, settings: WrightSettings, skills) -> list[Tool]:
        root = self._root or Path.home()
        shared = [
            *shared_tools("coding", settings, root, image_tool(self._root, None)),
            *SessionTools.deferred(seen_mcp_tools(self._root)), *build_knowledge_tools(None),
        ]
        return main_agent_tools(
            build_agent_tools(None, shared, depth=0, max_depth=1, enable_scheduling=True),
            mode="coding", disabled=settings.tools.disabled, browser=object() if has_browser("coding") else None, memory=_MemoryText(settings),
            skills=skills,
        )

    def _has_servers(self) -> bool:
        try:
            view = mcp_config_service(self._root).describe()
        except Exception:
            return False
        return any(server.get("enabled", True) for server in view.get("servers", ()))

    def _locked(self, key: str) -> str:
        """The environment variable that decides a setting."""
        if not key:
            return ""
        spec = next(spec for spec in SETTING_SPECS if spec.key == key)
        environment = self._service.store.environment()
        return next((name for name in spec.env if (environment.get(name) or "").strip()), "")


def _default() -> Work:
    """What new conversations are told, as a work."""
    return Work(id=DEFAULT_WORK, name="", instructions=default_instructions(works_store()))


def _by_server(rows: Sequence[dict[str, Any]], tools: Sequence[Tool]) -> dict[str, int]:
    """What the tools of each MCP server cost."""
    cost = {row["name"]: row["tokens"] for row in rows if not row.get("off")}
    found: dict[str, int] = {}
    for tool in tools:
        found[server_of(tool)] = found.get(server_of(tool), 0) + cost.get(tool.name, 0)
    return found


def _all_tools(settings: WrightSettings) -> WrightSettings:
    return replace(settings, tools=replace(settings.tools, disabled=()))


def _add_switched_off(view: dict[str, Any], full: dict[str, Any], disabled: Collection[str]) -> None:
    """List the tools that are switched off too, with what they would cost. ``full`` is the view without switches."""
    # Without commands these are already among the tools for reading.
    reading = {tool["name"] for row in view["blocks"] for tool in row["tools"]}
    there = {tool["name"]: tool for tool in view["search"]}
    view["search"] = [
        there.get(tool["name"]) or {**tool, "off": why_off(tool["name"], disabled)}
        for tool in full["search"] if tool["name"] not in reading
    ]
    for row, whole in zip([view["basic"], *view["blocks"]], [full["basic"], *full["blocks"]], strict=True):
        there = {tool["name"]: tool for tool in row["tools"]}
        row["tools"] = [
            there.get(tool["name"]) or {**tool, "off": why_off(tool["name"], disabled)} for tool in whole["tools"]
        ] + [tool for name, tool in there.items() if name not in {tool["name"] for tool in whole["tools"]}]
        if not there and whole["tools"] and "id" in row:
            row["needs"] = whole["needs"] or "tools"
            view["on"] = [name for name in view["on"] if name != row["id"]]


def _never_on(settings: WrightSettings) -> set[str]:
    """Blocks that are off until someone asks for them, and nobody has."""
    return {item.id for item in BLOCKS if item.switch and not _DEFAULT_ON[item.switch] and not settings.value(item.switch)}


__all__ = ["BlockSettings", "chosen_blocks"]
