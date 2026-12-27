# Keep working until a goal is reached

[User guide](README.md) · [简体中文](zh-CN/goals.md)

Normally the agent stops after each turn and waits for you. With a goal it goes on by itself until the goal is reached, it cannot go on without you, or a limit is used up. This works in the Web console, the terminal, editors and [scripts](#in-a-script).

```text
/goal All tests in tests/api pass and `ruff check` reports nothing
```

The first turn starts at once, with the goal as your message. After each turn a separate, smaller model reads what the agent said, which tools it called and what they returned, and decides whether the goal is reached. If not, it says what is missing and the next turn starts. The agent cannot declare the goal reached itself.

## Write a goal that can be checked

The check only sees the conversation. It cannot run anything itself.

- Name an end that shows, such as a command that must succeed or a file that must exist.
- Say how to prove it: "`npm test` exits with 0".
- Say what must not change on the way: "without editing other tests".
- Put long requirements in a file and name it. A goal can have up to 4,000 characters.

## Limits

There is no limit unless you set one. Put it before the goal:

```text
/goal --turns 20 --tokens 500k Move every page to the new components
```

At a limit the goal pauses. Going on allows the same amount again. Tokens read from the provider's cache do not count. You can also write a condition into the goal, such as "or stop after 10 turns".

## Follow, pause and end it

| Command | What it does |
|---|---|
| `/goal` | Shows the goal, how it stands and what the last check said |
| `/goal pause` | Starts no further turn. The current one finishes |
| `/goal resume` | Goes on |
| `/goal clear` | Ends the goal. The conversation stays |

In the Web console the goal is shown above the message box, with buttons for the same; click it for the whole goal and the last check. Stopping a turn pauses the goal too. A session has one goal; setting another replaces it.

You can send messages while it works. They are handled first, then the work goes on.

## When it stops by itself

- **It needs you.** Something only you can give is missing, or the goal cannot be reached. Answer, and it goes on.
- **The usage limit is reached.** If the provider says when the limit ends, as ChatGPT plans do, the goal goes on at that time, as long as Wright is open. Otherwise it pauses.
- **A model request fails.** Failures that usually pass are tried again after 1, 5 and 15 minutes. After that, or for other errors, the goal pauses.
- **Nothing happens.** After three turns in a row in which the agent used no tool, the goal pauses.
- **Wright was closed.** The goal is saved with its session. Open the session and go on when you are ready.

A goal works only in Agent mode, and it changes no permissions: what needs your approval still waits for it. Choose the [permissions](permissions.md) before you leave it alone. While commands or subagents run in the background, the check waits for them.

## In a script

```bash
wright -p "/goal --turns 10 Fix the failing tests; pytest must pass"
```

The run ends when the goal does. The exit code is 0 only if it was reached. With `--output json`, `goal` holds `objective`, `status`, `code`, `reason`, `turns` and `tokens`.
