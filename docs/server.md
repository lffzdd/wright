# Run Wright on a server

[User guide](README.md) · [简体中文](zh-CN/server.md)

On a server that is always on, work goes on when your own computer is off. You open it from your computer or from a phone.

The server needs Linux with systemd, and an account you reach with `ssh`.

## Set up the server

On the server:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
~/.local/bin/uv tool install git+https://github.com/lffzdd/wright
sudo apt install git bubblewrap ripgrep
wright background boot on
wright --doctor
```

`boot on` starts Wright with the system, before anybody logs in, and keeps it running when you log out. If the system does not allow that yet, it prints the one command to run first.

`wright --doctor` says what is missing. On Ubuntu 24.04 and later the sandbox needs a permission first; the command for that is printed there.

## Open it from your computer

Install Wright on your computer too, then:

```bash
wright connect me@server
```

Your browser opens the web console of the server. Names from `~/.ssh/config` work. `Ctrl+C` disconnects, and work on the server goes on. When the connection breaks, or the server restarts, it connects again by itself.

Everything goes through SSH: the server opens no port, and whoever may log in as you may use Wright.

## Models, projects and Git

In the console you just opened:

- **Models:** **Settings → Models**, as on your own computer. Keys are kept in `~/.wright/.env` on the server, which only your account there can read. Signing in with ChatGPT works through `wright connect`.
- **Projects:** choose **Add workspace** in the project menu. Pick a folder on the server, or clone a Git repository into it.
- **Git:** private repositories need a sign-in on the server. Open a terminal in the console and run `gh auth login`, or add an SSH key. Set your name there too: `git config --global user.name` and `user.email`.

## Open it from a phone

Set up a [relay](phone.md), which may run on the same server. Then turn on **Settings → General → Phone** in the server's console and pair the phone.

## After a restart

The console comes back with the system and opens the sessions it was working on. A turn that was cut off is marked and not repeated. Messages that were waiting go on, and so do [schedules](schedules.md).

## Update

```bash
uv tool upgrade wright
wright background start
```

The second command replaces the running console once it is idle.

## Security

The agent can do on the server what your account there can do. Use an account of its own rather than `root`, and give its Git sign-in access only to the repositories it works on.
