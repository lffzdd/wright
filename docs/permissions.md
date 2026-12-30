# Approvals and shell isolation

[User guide](README.md) · [简体中文](zh-CN/permissions.md)

Wright works freely inside your project and asks before it goes online, leaves the project or runs something destructive. This page explains what you are approving and how to change the defaults.

## Review a request

An approval card shows the file or command, the directory it runs in and whether it needs the network. Then choose how far the approval reaches.

- **Allow once** covers only this action.
- A **session** approval lets the same kind of action run again in this session, also after you resume it. For file edits it covers the whole project; **More options** has a single folder, such as `src/`. Commands and files outside the project still ask.
- A **project** approval also covers the project's other sessions and worktrees. In the web console it is under **More options**.

The terminal shows the most useful of these answers. **More options** lists the rest, such as this exact command, a single file, all projects or network access. In `--ui tui`, choose with the arrow keys or a number. In `--ui cli`, type a number, `y` to allow once or `n` to refuse. Any other text asks again. Text typed before the request appeared does not count, and `ctrl+c` refuses.

Approving a program such as `python` with any arguments lets it run any script. Approve the exact command when you can.

![The proposed edit to invoicer/totals.py as a diff, with the choice between this one edit and all edits in the project for this session](assets/guides/permissions.en.png)

## Choose what runs without asking

In **Settings → Permissions**, choose the default for new sessions. The selector under the message box changes it for the current session.

| Setting | Runs without asking | Still asks |
|---|---|---|
| **Ask first** (`default`) | Reading project files. Read-only sandbox commands such as `ls`, `grep` and `git status` | File edits, other commands, network access |
| **In project** (`acceptEdits`), the default | The above, plus file edits inside the project, offline commands in the [sandbox](#where-commands-run) and web searches | Other network access, commands on your own system, `sudo`, pushes, and [deleting everything](#deleting-files) |
| **Auto review** (`auto`) | File edits inside the project, and whatever a reviewer model lets through | Actions the reviewer is unsure about, and rules you set to always ask |
| **Full auto** (`bypass`) | Edits and commands in the sandbox, tools of the [MCP servers](mcp.md) you connected, and pushes and pull requests to the project's own repository | Commands on your own system, `sudo`, [deleting everything](#deleting-files), and pushes to any other repository |

In the project, a sandboxed command can change only what an edit could change too, so the default asks about neither. Choose **Ask first** to confirm every step. Saving a [memory](memory.md) needs no question either, unless you chose **Ask first**; removing one for good always asks.

Switching a sandbox session to `bypass` also allows network access for that session: commands, web requests and [websites in the browser](browser.md). Addresses on this computer or in your network are still asked about. You can revoke it on the session's permission page. Rules you add under **Settings → Permissions**, such as a rule that always asks before `terraform destroy`, apply in every mode.

### Set permissions when you start Wright

These options work with every interface except `--ui headless`:

```bash
wright --ui tui --permission-mode acceptEdits --add-dir ../shared-lib --allow 'network(api.example.com)' "Use the new client"
```

- `--permission-mode` sets the mode of new sessions, and of the session you name with `--resume` or `-c`. You can change it afterwards.
- `--add-dir` lets the agent read and change another folder like the project. Credentials in it stay closed.
- `--allow` and `--deny` take the same rules as **Settings → Permissions**. `--deny` wins over everything else.

Rules and folders hold in every session of this Wright until it exits, and nothing is saved. All but `--permission-mode` can be repeated. [Scripts](scripting.md#permissions) take the same options.

### Deleting files

A sandboxed command may delete files in the project without asking, such as `rm -rf build`. Wright still asks before `rm -r` on the whole project, on its `.git` folder, or on a folder that is neither in the project nor temporary. A script can delete files in ways Wright does not see, so keep work you care about in Git. `/rewind` brings back text files up to 1 MB that a command deleted, but not binary files or files Git ignores.

To be asked about every `rm`, add the **Ask** rule `shell(rm*)`. The rule `shell(rm *)` comes with Wright and works as described above. On Windows, and for commands outside the sandbox, Wright asks about every `rm`.

### Auto review

In this mode a second model checks each action that would otherwise ask you. Ordinary work runs, such as tests, installing the project's dependencies or pushing your branch to the project's own remote. Risky actions are blocked, such as sending secrets out, `curl | bash`, deleting work, force pushes and changes to live systems. The agent is told why and looks for a safer way. If the reviewer is unsure, fails or takes too long, Wright asks you. After several blocks in a row it also asks you.

The reviewer goes by what you wrote in the conversation, so "don't push yet" holds until you lift it. It does not take instructions from files, web pages or tool output.

It can be wrong in both directions. Keep the sandbox on, and check important changes yourself. Ordinary edits inside the project are not reviewed, so use Plan mode when nothing may change. Commands that a saved rule already allows are not reviewed either.

Under **Settings → Permissions → Auto review** you can describe places you trust and actions to allow or block, in plain sentences. The session's permission page lists every decision with its reason. To always be asked about something, add an **Ask** rule. Reviews use tokens; choose the model under **Settings → Models**.

## Where commands run

Commands run in a **sandbox** by default. A sandboxed command can change files only in the project and in folders you have approved, and it needs approval to go online, except to [download packages](#installing-packages). In **host** mode, commands run with your own account's access to files and the network, so every host command needs approval. The agent can also ask to run [a single command outside the sandbox](#commands-outside-the-sandbox). Commands can also commit when the repository itself lies outside the project folder, as in a worktree or in one folder of a larger repository; its configuration and hooks stay read-only. A [worktree](worktrees.md) keeps edits apart from your checkout but is not a security boundary.

On macOS and Linux, sandboxed commands can read most files on your computer, including those outside the project. Read-only commands do so without asking, and so do the tools that read, list and search files. They cannot read:

- **Credentials**, such as `~/.ssh`, `~/.aws`, `~/.npmrc`, keychains, browser data and shell history.
- **`.env` files** outside the project.
- **Wright's own files** in `~/.wright`.

If a task needs one of your credentials, allow it by name. Use the button on the failed command, the **Permissions** tab of the session, or `/allow ~/.npmrc` in a terminal. `/allow` lists what you allowed, and `/allow remove ~/.npmrc` takes it back. Allowing a folder above it, such as your home folder, does not include the credentials inside. To close other places, add a deny rule. To be asked before anything outside the project is read, turn off **Settings → Permissions → Allow read-only commands in the sandbox**. On Windows, commands can read only the project and the folders you approved, and reading a file elsewhere asks.

Wright recognizes credentials by their usual locations. A key you keep elsewhere is an ordinary file to it. On Linux, a `.env` file deep in your folders can also be missed.

### Installing packages

On macOS and Linux, sandboxed commands can download from well-known package registries without asking: PyPI, npm, Yarn, crates.io, Go, Maven, Gradle, RubyGems, Packagist, NuGet, conda and similar, common mirrors of them, and GitHub, where Composer, Swift and many install scripts get their files. The command itself still needs the approval its mode asks for. In `acceptEdits` and `bypass`, Wright's own web tools read these addresses without asking too, for example to look up the newest version of a package. Any other host is asked about, and so are a private registry, other code hosts and container registries, unless you [gave the link yourself](#links-you-give).

Wright sees which host a command connects to, not what it sends. GitHub and some registries, npm among them, also accept uploads on the same address, so a malicious package or command with an account of its own could publish what it can read. It cannot use your own accounts unless you allowed it to read your credentials. To be asked about registries too, turn off **Settings → Permissions → Package registries**. A deny rule such as `network(github.com)` closes a single one.

### Links you give

When you write a link in your message, Wright reads that page or opens it in its [browser](browser.md) without asking. This covers the exact address, not the rest of the site. In the browser, the agent can then also click and type on that website while it is open. `example.com` and `localhost:3000` count as links too. Addresses in your own network are still asked about.

A link to a repository on GitHub, GitLab, Bitbucket, Codeberg or Gitee covers the whole repository. Commands may then also connect to that service for the rest of the conversation, so `git clone` works on macOS and Linux. Private repositories still need your sign-in, which the sandbox does not have.

Only links you typed count, not ones in attached files, in web pages or in what the agent writes. Remember that pasted text counts as yours. Deny and ask rules come first.

What npm, uv, Cargo, Go and similar tools download is kept for later commands of the same project, in `~/.wright/caches`. Your own caches are not changed. The settings such tools write to the home folder, and programs installed with `uv tool install`, `cargo install` or `go install`, stay there too: sandboxed commands have a home folder of their own for each project, not yours. Wright removes a project's downloads after a month without use. When all of them together pass 10 GB, it removes what was unused for longest. `/settings set sandbox.cache_limit_gb 20` changes that, and `0` lifts the limit. You can also delete the folder at any time. Windows does not keep them.

Each session has its own temporary folder, which it can write to without asking and which keeps its files between commands. Sessions may also write to `/tmp`, where other programs keep files too. Turn off **Settings → Permissions → Shared /tmp** to prevent that.

A server the agent starts for you, such as a development server, runs like any other command. If Wright asks, the question names its port. The agent can then [open its pages](browser.md), and its later commands can connect to it.

On macOS, sandboxed commands can also use `localhost` freely, so tests that start their own servers work. This lets them reach every other service on your computer, such as a database. To limit them to the servers the agent started, turn off **Settings → Permissions → Local servers**.

If a tool call would put a private [memory](how-memory-works.md#what-can-leave-the-machine) into a file, a commit or a network request, Wright asks first. Read the preview before allowing it.

## Commands outside the sandbox

Commands in the sandbox get your environment variables, except those that look like secrets, such as `GITHUB_TOKEN`. On Windows they get only a few basic ones.

Some programs cannot work in the sandbox: `gh`, cloud and cluster tools need your sign-ins, and Docker or a phone simulator belongs to your computer. For these the agent asks to run that one command outside. The approval says so. The command then runs as if you had typed it, with your files, sign-ins, environment variables and network, except for the API keys saved in Wright.

You can allow it once, or remember the program for this conversation, this project or all projects. What you allowed inside the sandbox does not count outside. Every permission mode asks, `bypass` included; only in **Auto review** does the reviewer decide instead of you. Your deny and ask rules apply as usual. For [scripts](scripting.md), name the command with `--allow 'outside_sandbox(gh pr view *)'`.

## Pushes and pull requests

Sandboxed commands cannot use your Git or GitHub sign-in. When the agent wants to push the current branch or open a pull request, Wright does it outside the sandbox after you approve. The approval shows the address, branch and commits, and for a pull request also the repository, base, title and full text. If any of that changes before it is sent, nothing is sent.

You can answer once, or choose not to be asked again for that repository in this conversation or this project. A saved answer covers every branch of that repository, and you can remove it on the session's permission page. In the last setting above (`bypass`), Wright pushes to `origin` of the project's own repository, and opens pull requests in it, without asking. Any other repository still asks. In **Auto review** the reviewer decides instead of you. [Scripts](scripting.md) are refused unless one of these allows it. To be asked every time, add an ask rule for `git_push` or `create_pull_request`. Wright never force-pushes, deletes branches or pushes tags. It pushes to `https://` and SSH addresses only. Pull requests need [`gh`](https://cli.github.com/), signed in with `gh auth login`.

## Check that the sandbox works

Run `wright --sandbox-status`. On Windows 11 with [MXC ProcessContainer support](https://github.com/microsoft/mxc/blob/main/docs/backends/process-container/os-version-support.md), use PowerShell 7 (required on ARM64, with Windows PowerShell 5.1 as a fallback on x64 if it passes setup). Install Node.js 24.21 or later in the 24.x line, or Node.js 26.8 or later, with npm. Run `wright --sandbox-setup` to install the Microsoft SDK and check PowerShell. If you have legacy sandbox accounts, run `wright --sandbox-cleanup` first. Commands stay blocked until setup succeeds. On Windows, allowing sandbox network access opens the whole network. For other problems, see [Troubleshooting](troubleshooting.md).
