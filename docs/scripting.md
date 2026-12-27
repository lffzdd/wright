# Run Wright from a script

[User guide](README.md) · [简体中文](zh-CN/scripting.md)

`--prompt` runs one task without an interface, prints the answer and exits.

```bash
wright -p "Which command runs the tests? Answer with the command only."
```

Text piped in goes with the prompt. Without a prompt, it is the prompt:

```bash
git diff | wright -p "Review this change"
wright -p < task.md
```

Long input is kept as a file that the agent reads as needed, up to 40 MB. In a loop such as `while read`, add `< /dev/null`; otherwise the first run takes the rest of the loop's input.

`--attach FILE` adds an image or any other file and can be repeated:

```bash
wright -p "Why is the button cut off?" --attach screenshot.png --attach src/button.css
```

`--workspace`, `--model`, `--resume SESSION_ID` and `-c` work as usual. The session is saved, so you can open it in the Web console afterwards.

If the session you resume is running in another Wright, your message becomes its next turn there and the answer is printed here. That session keeps its own settings, so `--model`, `--permission-mode`, `--allow`, `--deny`, `--add-dir`, `--json-schema`, `--max-steps` and `--background-wait` are refused. Approvals are answered by the people who have it open. Add `--fork-session` to run in a copy with your own settings instead.

## Permissions

Nobody can approve anything during the run. Whatever would normally ask is refused and listed on standard error, with the `--allow` rule that lets another run do it where a single rule is enough. Your saved rules still apply. A run uses the mode you saved there; unless you changed it, that is `acceptEdits`. Use `--permission-mode` to choose another for this run only:

| Value | Runs without asking |
|---|---|
| `default` | Reading and some read-only commands |
| `acceptEdits` | The above, plus file edits inside the project and commands in the sandbox, which can [install packages](permissions.md#installing-packages) but reach no other host |
| `auto` | File edits inside the project, and what a [reviewer model](permissions.md#auto-review) lets through. What it blocks or is unsure about is refused |
| `bypass` | `acceptEdits`, plus pushes to the project's own repository and tools of your [MCP servers](mcp.md#approving-tools) |
| `plan` | Reading only. The answer is a plan; run `wright -c -p "Go ahead" --permission-mode acceptEdits` to have it carried out |

The mode is not saved with the session, so continuing it later asks as usual. Unlike in the Web console, `bypass` does not add network access: commands reach only package registries and the hosts that your saved rules allow. A session saved in Plan mode stays read-only.

See [Approvals and shell isolation](permissions.md) for what each mode still refuses.

```bash
wright -p "Fix the failing test" --permission-mode bypass --max-steps 50
```

To allow only what the task needs, name it with `--allow`. `--deny` refuses something whatever else allows it. Both can be repeated, hold for this run only and take the rules of **Settings → Permissions**: a tool such as `edit`, commands such as `shell(npm test *)`, or [tools of an MCP server](mcp.md#approving-tools).

```bash
wright -p "Fix the failing test" --allow edit --allow 'shell(npm test *)' --allow 'mcp__github__get_*' --deny 'shell(git push *)'
```

- A command joined with `&&`, `||`, `;` or `|` runs when each of its programs is allowed. On Windows such a command needs `--permission-mode` instead.
- `--allow 'shell(rm *)'` also answers the confirmation that Wright asks for before such commands. Ask and deny rules you wrote yourself still hold.
- `--allow 'network(example.com)'` lets commands reach that host.
- `--allow 'outside_sandbox(gh pr view *)'` lets the agent run that command [outside the sandbox](permissions.md#commands-outside-the-sandbox), with your sign-ins. `shell(...)` rules do not allow this.
- `--add-dir ../shared-lib` lets the agent read and change another folder like the project.
- A rule that names no tool stops the run before it starts, with the likely spelling.

A run ends when its work is done, commands in the background included. Commands that listen on a port are servers: the run does not wait for them and stops them at the end. On Windows, Wright knows only the servers whose ports the agent named.

Some commands never end, such as one that watches files. Once the agent is done, the run waits up to 10 minutes for commands in the background, then stops them and lists them on standard error. Choose another time in seconds with `--background-wait`; 0 does not wait.

To let the agent go on over several turns until a result is reached, start the prompt with [`/goal`](goals.md#in-a-script).

## Read the result

`--output json` prints one JSON object with `status`, `answer`, `error`, `error_code`, `session_id`, `steps`, `seconds`, `usage`, `changes` (files this run and its subagents changed, not those of earlier runs of a continued session; a renamed one has `renamed_from`; what a command wrote until it was stopped at the end is included), `unfinished` (commands stopped while they still ran in the background) and `refused`. Entries that the reviewer of `auto` blocked also have a `reason`; `allow` is the `--allow` rule that would have let the call run, if one is enough.

`error` is written for people, in the interface language. Scripts should check `error_code`, which stays the same, such as `error.key_refused`, `error.model_unreachable` or `error.session_not_found`. It is empty for other errors.

### Get data of a fixed shape

`--json-schema` takes a [JSON Schema](https://json-schema.org), written out or as a file. The run then ends with a result that fits it, and standard output holds only that JSON:

```bash
wright -p "Which packages does this project need at run time?" --json-schema deps.schema.json | jq '.dependencies'
```

- With `--output json` or `stream-json` the result is in `structured_output`, next to the other fields.
- If the agent does not hand in a fitting result, the run fails with `error.result_missing` and exit code 1.
- The top level must be `"type": "object"`, and `$ref` can only point inside the schema.
- Wright checks the shape, not whether the values are right. A `description` on each field helps the model.

### Follow the progress

`--output stream-json` reports progress as it happens, one JSON object per line. Every line has a `type`:

| `type` | Other fields |
|---|---|
| `start` | `session_id`, `workspace`, `model` |
| `message` | `text` the agent wrote before it used a tool |
| `tool_start` | `id`, `tool`, `arguments` |
| `tool_end` | `id`, `tool`, `ok`, and `error` when it failed |
| `notice` | `text`: trouble on the way, such as a failed model request that is tried again, or a session that could not be saved |
| `result` | The fields of `--output json`. Always the last line |

Lines from a subagent also have `agent`. Ignore types and fields you do not know, because later versions can add some.

### Exit code

The exit code is 0 when the run completed, 1 when it failed and 130 when it was interrupted with Ctrl+C. A run that is ended with `SIGTERM`, by `timeout` or a cancelled CI job for instance, stops its commands, still prints its result with the status `cancelled`, and exits with 143. A completed run can still have refused steps or an unfinished task, so check `refused` and test the changes.
