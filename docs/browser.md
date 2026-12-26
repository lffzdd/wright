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

The browser is not yours: it has none of your sign-ins, cookies or history, and you do not see its window. It downloads no files.

- **Pages on this computer** can only connect to the servers this conversation started and to a page you approved. From the internet they load fonts, libraries and sample pictures from well-known public hosts such as Google Fonts, jsDelivr and Unsplash. Nothing else loads, unless you allow its host under **Settings → Permissions**, for example `network(api.example.com)`; a deny rule keeps a well-known host out too. The conversation lists what was blocked, because the page may look different for you.
- **Files of the project** open without a server. Wright serves them on this computer to its own browser only. Hidden files such as `.env` stay out.
- **Websites** load what they need from the internet and cannot reach this computer or your network. Rules that deny a host apply here too.

The two never mix: when the agent goes from one to the other, the browser starts empty. Moving on from a website you signed in to loses that sign-in.

If a server accepts connections from your whole network, Wright says so and suggests how to limit it to your computer.

To turn the browser off, open **Settings → Tools** and switch off **BrowserOpen**.
