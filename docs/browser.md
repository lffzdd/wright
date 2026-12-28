# Use pages in a browser

[User guide](README.md) · [简体中文](zh-CN/browser.md)

Wright can start your project, open its pages in a browser of its own, click and type in them, read console errors and failed requests, switch to a phone size, and take screenshots. It uses this to find the cause of a problem and to check its own fix. It can also open websites, such as your staging or live site, or documentation that needs scripts to show. Available on macOS and Linux.

## Install

The browser support is optional. Add it to an installed Wright with:

```bash
uv tool install --force "wright[browser] @ git+https://github.com/lffzdd/wright"
```

It uses the Chrome or Edge you already have. Without either, Wright tells you the command that installs a browser for it. `wright --doctor` shows whether the support is installed.

## Use it

Describe the problem and ask for a check, for example:

> On a phone the page scrolls sideways. Fix it and make sure it looks right on a phone and on a desktop.

> Open https://staging.example.com and check that the new sign-up form shows an error for a wrong address.

Screenshots appear in the conversation. Select one to see it in full size.

## What you are asked

| What | Asked? |
|---|---|
| Starting a server on a port | Like any command. The question names the port |
| Opening, clicking and typing in pages of a server that this conversation started | No |
| Opening a file of the project, such as `report.html` or `chart.svg` | No, unless your rules close the file |
| Opening a page of any other program on this computer | Yes, every time, unless you allowed that address |
| Opening a [link you gave](permissions.md#links-you-give) in your message, also one on this computer | No |
| Opening a website | Yes, once for each website. You can allow it for this conversation, this project or always |
| Clicking and typing in a website you allowed | No |
| Running a script of the agent's own in a website | Yes, every time |
| Following a link to another website | Yes, before the agent sees that page |
| Opening an address in your own network, such as a router | Yes |

In the `bypass` setting, sandboxed commands start servers without asking. If the session may use the network, websites open without asking too. Pages of other programs and addresses in your own network are still asked about.

## What the browser can reach

This is about Wright's own browser, which it uses unless you ask for [yours](#use-your-own-browser). It has none of your sign-ins, cookies or history, and you do not see its window. It downloads no files.

- **Pages on this computer** can only connect to the servers this conversation started and to a page you approved. From the internet they load fonts, libraries and sample pictures from well-known public hosts such as Google Fonts, jsDelivr and Unsplash. Nothing else loads, unless you allow its host under **Settings → Permissions**, for example `network(api.example.com)`; a deny rule keeps a well-known host out too. The conversation lists what was blocked, because the page may look different for you.
- **Files of the project** open without a server. Wright serves them on this computer to its own browser only. Hidden files such as `.env` stay out.
- **Websites** load what they need from the internet and cannot reach this computer or your network. Rules that deny a host apply here too.

The two never mix: when the agent goes from one to the other, the browser starts empty. Moving on from a website you signed in to loses that sign-in.

If a server accepts connections from your whole network, Wright says so and suggests how to limit it to your computer.

## Use your own browser

Some pages only open with your sign-ins: an issue tracker, an admin page, a company site. For those, Wright can work in the browser you use every day, in tabs of its own.

Set it up once, under **Settings → Tools → Your browser** or with `wright browser setup`. Both show the two steps that only you can do: turn on Developer mode at `chrome://extensions` and load Wright's extension from the folder shown. It works with Chrome, Edge, Brave, Arc, Vivaldi, Tabbit and Chromium on macOS, and with Chrome, Edge, Brave, Vivaldi and Chromium on Linux.

Then say that you mean your browser:

> In my browser, open our issue tracker and assign the urgent issue nobody has taken to me.

- **You are asked before each website**, in every permission setting, also in `bypass`. You can allow a website once, for the conversation, for the project or always. On a website you allowed, the agent acts as you: it can click, fill in and send forms.
- **A website you did not allow stays closed.** The agent can neither read nor change it, also when a link leads there or an allowed page shows it in a frame.
- **Your other tabs are out of reach.** The agent works in its own tabs, in a tab group called Wright. It cannot read cookies or saved passwords.
- **Take it back at any time.** Remove a website under **Settings → Tools → Your browser**; it is closed from the next step on. Under **Settings → Permissions** you can also write rules yourself, such as `user_browser(github.com)`, `user_browser(*.example.com)` for a site with everything under it, or a deny rule for a site that must never open. To stop everything at once, select Wright's button in the browser and then **Stop**, or close the tabs.

While the agent works, the browser shows that Wright is debugging it. Its **Cancel** button also ends the connection.

`wright browser` shows whether a browser is connected. `wright browser remove` takes back what setup did; remove the extension itself in the browser.

To turn the browser off, open **Settings → Tools** and switch off **BrowserOpen**.
