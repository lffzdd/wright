# Keep working without a terminal

[User guide](README.md) · [简体中文](zh-CN/background.md)

On macOS and Linux, work does not end with the window it was started in. On Windows, Wright still ends with its console.

## Close the terminal

Close the window while Wright works, and it finishes the turn. If it needs an approval, it waits for you.

When you leave with `/exit` and something is still going on, Wright asks whether to go on in the background, stop, or stay. `/background` (`/bg`) leaves at once.

To come back, run `wright` in the project and open the session with `/resume`, open it in the web console, or use the id that Wright printed:

```bash
wright background attach SESSION_ID
```

A session in the background ends by itself when its work is done. The conversation is saved. A server that Wright started ends with it, and commands that go on alone get at most an hour.

## Start a task in the background

```bash
wright --bg "Run the tests and fix what fails"
```

## See and stop what runs

```bash
wright background
```

lists the sessions that run on this machine, in a terminal or without one, and shows which of them need you.

```bash
wright background stop SESSION_ID
```

stops one session. Without an id, it stops everything in the background, and schedules wait until you start Wright again. `wright background logs` shows the end of the log.

## Leave the web console running

Close the terminal in which you started the web console, and its page goes on working. Run `wright` again to open the same console. It ends after 10 minutes without a page, work or schedules. Ctrl+C in the terminal ends it at once.

To keep it running for good, turn on **Settings → General → Always running**, or run:

```bash
wright background start
```

It runs the [schedules](schedules.md) of every project. After a crash it starts again and opens the sessions it was working on: a turn that was cut off is not repeated, and messages that were waiting go on. After an update of Wright, the same command replaces the older console once it is idle.

**Start when I log in** on the same page, or `wright background login on`, starts it with your computer. It writes a LaunchAgent on macOS and a systemd user unit on Linux.

When you close the last Wright of a project that has schedules, the background console starts by itself, unless you stopped it with `wright background stop`.

## Turn it off

Turn off **Settings → General → Keep working after the terminal is closed**, or set `WRIGHT_SESSION_KEEP_RUNNING=false`. Wright then ends with its terminal.
