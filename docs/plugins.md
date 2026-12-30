# Plugins

[简体中文](zh-CN/plugins.md)

A plugin is a folder that brings skills, subagents, MCP servers, language servers and hooks along, installed in one step. Wright uses the layout of Claude Code plugins and also knows the one of Codex, so many of those work as they are.

## Find one

In the web console, open **Settings › Plugins › Discover**. It starts with featured and popular plugins. [MCP servers](mcp.md) stand there too, and one search finds both. Show only one kind, such as what brings skills or hooks, and install with a click. Click a card to see what the plugin brings, what it runs and which parts do not work in Wright, or to open its source code.

The button at the top right chooses the marketplaces. Only Claude official is on at first; Claude community, Anthropic office work, Codex official, Trail of Bits and Superpowers are listed too. Anyone can submit to the community one, so look closely before you install.

In a terminal:

```bash
wright plugin search review
```

```bash
wright plugin install code-review@claude-plugins-official
```

The name alone is enough when only one marketplace has it. A marketplace is a repository or a folder with `.claude-plugin/marketplace.json` or `.agents/plugins/marketplace.json` (Codex). Add others with **Add another marketplace**, or:

```bash
wright plugin marketplace add OWNER/REPO
```

`marketplace list`, `marketplace update` and `marketplace remove` manage them. Wright downloads a list again when it is older than a day. Removing a marketplace keeps the plugins you installed from it.

## Install from an address

```bash
wright plugin install anthropics/claude-code commit-commands
```

The source is `OWNER/REPO` on GitHub, the address of a Git repository, or a folder on your computer. When a repository lists several plugins, add the name of the one you want; without it, Wright prints the names. `--ref` picks a branch, a tag or a full commit.

Wright shows what the plugin contains. If it brings hooks or MCP servers, Wright lists those programs and addresses and asks first, because they run outside the sandbox. In scripts, answer with `--yes`. Only install plugins you trust: their skills and subagents also tell the model what to do.

New sessions use the plugin:

- **Skills and commands** are called `/plugin:skill`, for example `/commit-commands:commit`. Wright also uses them by itself when they fit.
- **Subagents** are called `plugin:agent`. Ask for one by name.
- **MCP servers** are called `plugin-server`. A server of the same name in your own `mcp.json` wins. See [MCP servers](mcp.md).
- **Hooks** run in every session, beside the ones in your hooks file. What a hook tells you appears as a notice; what it tells the model is added to the conversation.

- **Language servers** report the errors an edit causes and find symbols, for more languages than Wright [covers by itself](configuration.md#language-servers-errors-after-an-edit-and-finding-symbols). They run in the sandbox, so installing one asks nothing. Install the program it needs yourself, for example `intelephense` for PHP:

```bash
wright plugin install anthropics/claude-plugins-official php-lsp
```

## Manage them

In the web console, open **Settings › Plugins** to install, update, switch and remove plugins. In a terminal:

```bash
wright plugin list
```

```bash
wright plugin update
```

`update` takes one name, or updates all. It asks again when a new version runs other programs. `disable NAME` and `enable NAME` switch a plugin; `remove NAME` deletes it. `wright --doctor` names the parts of installed plugins that cannot be used.

Copies are in `~/.wright/plugins`. The agent can read them and run their scripts under the usual permissions, and can never change them.

## Write one

```text
my-plugin/
  .claude-plugin/plugin.json    {"name": "my-plugin", "version": "0.1.0", "description": "..."}
  skills/review/SKILL.md        a skill, see skills.md
  commands/ship.md              a skill in a single file
  agents/tester.md              a subagent, see subagents.md
  .mcp.json                     the format of mcp.json
  .lsp.json                     language servers, in the format of Claude Code
  hooks/hooks.json              the format of Claude Code, or of Wright's hooks file
```

Every part except `plugin.json` is optional. `.wright-plugin/plugin.json` works too and wins over the other; the `.codex-plugin/plugin.json` of Codex comes last. In skills, MCP servers, language servers and hooks, `${CLAUDE_PLUGIN_ROOT}` is the plugin's folder and `${CLAUDE_PLUGIN_DATA}` a folder that survives updates; the same names with `WRIGHT_` work as well.

Install your folder with `wright plugin install ./my-plugin`. It is used where it is, so each new session sees your changes.

## What differs from Claude Code

- Hooks written for Claude Code run for these events: `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `Stop`, `SubagentStart`, `SubagentStop`, `PreCompact` and `PostCompact`. They see Wright's tools under the names they know, such as `Bash` and `Edit`. A push or a pull request looks like a `git push` or `gh pr create` command.
- Hooks for other events, and hooks that are a prompt, an agent, an HTTP request or an MCP tool, do not run. `wright plugin list` and **Settings › Plugins** name them. A `PreCompact` hook cannot stop the summary.
- A hook that answers "allow" saves you a question only inside the session's scope. It does not lift your own rules, a sandbox's network limit or the confirmation of a push.
- On Windows, hooks run in Git Bash when Git for Windows is installed, otherwise in PowerShell.
- A subagent's `model` such as `sonnet` is ignored; it uses the same model as other subagents. A subagent that limits itself with `disallowedTools` cannot be used.
- Language servers check edits and answer questions about symbols, without network access and without write access to the project. Those that need `user_config` cannot be used, nor can `sourcekit-lsp` (Swift) on macOS. None run on Windows yet.
- Output styles and status lines are ignored, and so are the ChatGPT connectors (`apps`) of Codex plugins.
