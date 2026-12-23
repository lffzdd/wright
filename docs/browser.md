# Check pages in a browser

[User guide](README.md) · [简体中文](zh-CN/browser.md)

Wright can start your project, open its pages in a browser of its own, click and type in them, read console errors and failed requests, switch to a phone size, and take screenshots. It uses this to find the cause of a problem and to check its own fix. Available on macOS and Linux.

## Install

The browser support is optional. Add it to an installed Wright with:

```bash
uv tool install --force "wright[browser] @ git+https://github.com/lffzdd/wright"
```

It uses the Chrome or Edge you already have. Without either, Wright tells you the command that installs a browser for it. `wright --doctor` shows whether the support is installed.

## Use it

Describe the problem and ask for a check, for example:

> On a phone the page scrolls sideways. Fix it and make sure it looks right on a phone and on a desktop.

Screenshots appear in the conversation. Select one to see it in full size.

## What you are asked

| What | Asked? |
|---|---|
| Starting a server on a port | Yes, with the port. You can allow the same command for the conversation or the project |
| Opening, clicking and typing in pages of a server that this conversation started | No |
| Opening a page of any other program on this computer | Yes, every time, unless you allowed that address |
| Websites outside this computer | Not supported |

In the `bypass` setting, sandboxed commands may use a port without asking. Pages of other programs are still asked about.

## What the browser can reach

The browser is not yours: it has none of your sign-ins, cookies or history, and you do not see its window. Pages in it can only connect to the servers this conversation started and to a page you approved. Fonts, scripts or data from other addresses do not load. The conversation lists those addresses, because the page may look different for you.

If a server accepts connections from your whole network, Wright says so and suggests how to limit it to your computer.

To turn the browser off, open **Settings → Tools** and switch off **BrowserOpen**.
