# Desktop app

[User guide](README.md) · [中文](zh-CN/desktop.md)

The desktop app puts the [web console](web-console.md) in a window of its own. You double-click it, with no terminal to open first. Sessions, settings and sign-ins are shared with the browser and the terminal.

## Install

Download the file for your system from [Releases](https://github.com/lffzdd/wright/releases). It brings everything Wright needs, so you do not install Python.

| System | File |
|---|---|
| macOS (Apple silicon) | `Wright-…-mac-arm64.dmg` |
| Windows 10 and 11 (x64) | `Wright-…-win-x64.exe` |
| Linux (x64) | `Wright-…-linux-x86_64.AppImage` or `…-linux-amd64.deb` |

While the installers are not signed, the system stops them the first time:

- **macOS**: open the app once, then choose **Open Anyway** in **System Settings → Privacy & Security**.
- **Windows**: choose **More info → Run anyway**.

## Update

When there is a new version, **Update** appears at the bottom of the sidebar and leads to **Settings → About**. On Windows and with the AppImage on Linux, the app updates itself there and starts again. So does a signed app on macOS; an unsigned one opens the download page, and you replace the app in Applications. The `.deb` is always updated from the download page.

## Build it from source

You need Node.js 22 or later. In the repository, run:

```bash
uv sync
```

```bash
cd desktop && npm ci && npm run app
```

The app is in `desktop/release/`, and you can move it to Applications. It uses the Wright of this repository, so the repository has to stay where it is. After you pull new code, open the app again.

To build an installer that brings its own Python, run `npm run dist`.

## Open a project

The first time, you choose the folder of a project. After that the app returns to the last one. For another project use **File → Open Folder**, or drop a folder on the icon.

The app uses the environment of your terminal, so commands and API keys are the same as there.

## Close the window or quit

Work goes on after you close the window. The Dock icon brings it back on macOS, and the icon in the notification area on Windows. On Linux, closing the window quits the app.

If sessions are still working when you quit, you are asked:

- **Keep Working**: the app closes and the work goes on. You find it there the next time. See [keep working without a terminal](background.md). Not available on Windows.
- **Stop and Quit**: what is being done stops. The conversation is saved.

If Wright already [runs in the background](background.md), the app uses that one, and quitting the app does not affect it.

## Notifications and the menu bar

While the window is not in front, you get a notification when Wright needs an answer or has finished. Click it to open that session. The number on the Dock icon counts the sessions that wait for you. The icon in the menu bar lists the sessions that are working.

`Ctrl+Option+W` (`Ctrl+Alt+W` on Windows and Linux) shows or hides the window from anywhere. Notifications and this shortcut are switched in the **Wright** menu on macOS and in the **File** menu elsewhere.

## Look at a website beside the conversation

In the panel on the right choose **＋ → Page** and enter an address such as `example.com`. You can go back and forward and sign in. Your sign-ins stay in this app, apart from Wright's own page. The agent does not see the websites you open here. To have it work with pages, see [look at pages with a browser](browser.md).

For pages on this machine, such as `localhost:3000`, you can point at an element and say what should change, as in the browser.

## When it does not start

The window shows what Wright said, with **Try again**. When Wright stops unexpectedly it is started again, and what you typed is still there. Only after several failures within 10 minutes does it stop and tell you.
