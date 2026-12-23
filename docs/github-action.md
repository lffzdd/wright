# Run Wright in GitHub Actions

[User guide](README.md) · [简体中文](zh-CN/github-action.md)

The action runs [one task](scripting.md) in a workflow: it reviews a pull request, answers a comment, or does any other job you describe. Runners need Linux or macOS.

Add your provider's key to the repository under **Settings → Secrets and variables → Actions**, and pass it in `env` under the name that [Wright uses](models.md), such as `OPENAI_API_KEY` or `DEEPSEEK_API_KEY`.

## Review pull requests

```yaml
name: Review
on: pull_request
permissions:
  contents: read
  pull-requests: write
jobs:
  review:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
          persist-credentials: false
      - uses: lffzdd/wright@main
        env:
          OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
        with:
          prompt: Review the changes of this pull request. Report real bugs only.
          comment: true
```

The pull request keeps one comment, which each new push updates. `fetch-depth: 0` gives the agent the history it needs to see the changes. GitHub does not pass secrets to pull requests from forks, so those runs fail.

## Answer comments

Without `prompt`, the comment or issue that started the workflow is the task. The agent also reads the title, the description and the last 30 comments.

```yaml
name: Wright
on:
  issue_comment:
    types: [created]
permissions:
  contents: read
  issues: write
  pull-requests: write
jobs:
  answer:
    if: contains(github.event.comment.body, '@wright')
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v4
        with:
          ref: ${{ github.event.issue.pull_request && format('refs/pull/{0}/head', github.event.issue.number) || '' }}
          fetch-depth: 0
          persist-credentials: false
      - uses: lffzdd/wright@main
        env:
          OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
        with:
          comment: true
```

Only people with write access can start a run this way. Name others in `allow-users`. GitHub uses the workflow file of the default branch for comments, so merge it there first.

## Let it change files

The default is read only. Allow what the task needs, then use the changed files in a later step. The action itself does not commit.

```yaml
      - id: wright
        uses: lffzdd/wright@main
        env:
          OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
        with:
          prompt: Update the changelog for the commits since the last tag.
          permission-mode: acceptEdits
          allow: |
            shell(npm test *)
      - run: git diff
```

## Inputs

| Input | Meaning |
|---|---|
| `prompt` | The task. Left out, the comment or issue is the task |
| `model` | `PROVIDER/MODEL`. Left out, the default model is used |
| `permission-mode` | `default` (read only), `acceptEdits`, `auto` or `bypass`. See [Permissions](scripting.md#permissions) |
| `allow`, `deny` | [Rules](scripting.md#permissions), one per line |
| `max-steps` | The most steps the agent may take |
| `json-schema` | The [shape of the result](scripting.md#get-data-of-a-fixed-shape), written out or as a file |
| `working-directory` | The project to work on |
| `comment` | `true` posts the answer on the pull request or issue |
| `allow-users` | Users without write access who may start a run, or `*` for everybody |
| `github-token` | Reads the thread and posts the comment. The default is the token of the workflow |

## Outputs

`answer`, `status` (`completed`, `failed` or `cancelled`), `structured-output`, `changed-files` (a JSON array of paths) and `result-file` (the whole result as JSON). The answer is also in the summary of the job. A run that does not complete fails the step.

Put an output into `env` and use the variable in your script. Writing `${{ steps.wright.outputs.answer }}` straight into `run` would let its text run as a command.

## What to watch out for

- Text on GitHub can try to mislead the agent. Give it only the permissions its task needs, above all when it reads what strangers wrote.
- The agent does not get `github-token`, and commands in the sandbox do not see your key. `persist-credentials: false` keeps the token out of the checked-out files too.
- Known keys and tokens are removed from the answer, the summary and the comment.
- On GitHub's own Linux runners the action installs Bubblewrap and allows unprivileged user namespaces, which the sandbox needs. On your own runners, install `bubblewrap` and `ripgrep` yourself.
- `@main` follows Wright's newest version. Use a commit instead of `main` to stay on one.
