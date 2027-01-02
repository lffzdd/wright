# Web console and sessions

[User guide](README.md) · [简体中文](zh-CN/web-console.md)

Run `wright` in your project. Wright opens a browser on `127.0.0.1` at port 9744, or the next free one, so you can bookmark it. With `wright --no-open`, open the printed URL yourself. It contains a sign-in token. Keep it private.

A browser stays signed in for 30 days after you last used it, also when Wright restarts. In a browser that is not signed in, run `wright open` in a terminal: it opens the running Wright signed in, and prints the address for any other browser. To sign out every browser, delete `~/.wright/web_secret` and restart Wright.

## Start a conversation

Type into the box in the middle of the page. The folder it works in is right below; it starts with the one you used last, and what you typed stays when you change it. Choose **No folder** for questions and anything that needs none of your files.

## See what it took along

Click the ring beside the send button. **Context** opens on the right and shows how much each part takes; click the ring again to close it. Point at a part to see why it is there and which memories Wright brought in by itself, or click it to read it word for word.

The preset stands at the top, as it does beside the title. Click it to open the blocks right there and put them on or off for this conversation: the numbers below follow at once. The change counts from your next message on. In a conversation that is already going, some models save less than a new one would, because what was said at the start stays to keep the cache.

## Follow a task

1. Choose **New session**, confirm the project and [working directory](worktrees.md), then send a request.
2. For a large review, try *“Ask two sub-agents to review error handling and test coverage separately. Summarize the findings without editing files.”* Inspect the individual results before acting on the summary.
3. Type `@` to name one of three things: a [preset](works.md#call-on-one-in-a-conversation), which then does that part; another conversation of the project, which is read when needed and not pasted in; or a file of the project. Keep typing to narrow the list.
4. Review [approval prompts](permissions.md) during the task. After a reply, use **View model requests** to step through calls and search for a file name or saved rule. Context estimates can differ from provider usage.
5. Open **Changes** to review files. It takes half the window, and the session list comes back when you leave it. You can also look at the last turn alone or at the whole branch, and open a file in your code editor (**Settings → Appearance → Code editor**). **Appearance** also sets the font and size of messages, and of code and the terminal. Closing a session keeps its directory and saved progress. A history preview shows files as they exist now.
6. To ask something, or have something small done, without interrupting the task, press `⌘;`, or choose **Side chat** from the **+** menu of the side panel. It knows the main conversation and can read and search files. It changes files or runs commands only when you ask, with the permissions of the main session, and its changes appear in **Changes**. It can use a model of its own, is saved with the session, and is not written to the main conversation. Open as many as you like, each in its own tab; closing a tab keeps the chat, and **Overview** lists them all to open again or delete. Select text on either side to quote it here or there; click a quote to go back to where it stands.

To run a command yourself, start the message with `!`, for example `!git status`. It runs in your own shell without approval or sandbox. The agent sees the output with your next message.

Mermaid code blocks in answers and Markdown files are drawn as diagrams. You can enlarge one or switch back to its source. Formulas are written as `$x$`, `$$x$$` or a ` ```math ` block, and in answers also as `\(x\)` and `\[x\]`. A diagram or formula that cannot be drawn shows its text.

## The side panel

**Overview** is always there. Everything else is a tab, opened from a card on the overview, a link in the conversation or the **+** menu. Each session keeps its tabs across a reload.

- One click in the file tree shows the file in the **Files** tab, where the next one replaces it (its title is in italics). Double-click it, or choose the pin, to give it a tab of its own.
- Every terminal has a tab, up to eight; closing the tab ends its shell. **Agent commands** lists what the agent ran. Right-click a terminal's tab to move the terminal under the conversation.
- **Page preview** shows a page that runs on this machine, such as `localhost:5173`, beside the conversation. A click on a local link in the conversation opens it here; hold `⌘` (or `Ctrl`) to use the browser as usual. Other sites open in the browser. To show Wright what you mean, press the pointer button beside the address (`⌘⇧D` or `Ctrl+Shift+D`), then click an element or drag an area; hold Shift to pick several, and use the up and down arrow keys to go to the element around it or inside it. Write what should change and press Enter to add it to your message, or `⌘Enter` (`Ctrl+Enter`) to send it right away. Wright gets your note, a picture, the page's address, the element's text, selector and style, and in development builds of React, Vue and Svelte the component and its file.
- Drag a tab to reorder it. Drag it to an edge of the panel to split it there, or onto another group to join it. **Split right** and **Split down** in its right-click menu do the same. Drag the bar between two groups to resize them; double-click it to make them equal.

## Plan first

For a large or risky change, switch the mode menu under the message box from **Agent** to **Plan**. Wright then reads the project and writes a plan, and changes nothing. To adjust the plan, reply with what should be different.

When you agree, choose **Start** above the message box. Wright leaves Plan mode and carries the plan out, asking for approval as usual. **Start, accept edits** also stops the questions about file edits in the project. In a terminal or an editor, type `/start` or `/start acceptEdits`; `/mode plan` turns Plan mode on.

## Take a turn back

Under a message choose **Edit and resend**, or **Regenerate reply** under an answer. That turn and everything after it leave the conversation. You edit the message where it stands, and the files those turns changed are listed before you send it. Keep **Restore files to before this message** checked to put them back; files created since are deleted.

Some files stay as they are, and the dialog says why: files that you or another program changed since, committed files, and binary or large files. Files that Git ignores and files outside the project are not restored. Saved memory stays.

## Look at a saved session

Opening a session from the sidebar only shows it. The conversation, the context details, the changes, the permissions and the side chats are read from what was saved. The session starts when you send a message, or change something: undo a change, commit, switch a permission, or ask in a side chat. The time in the list is when you last talked in it; looking at it, renaming it or changing its model does not move it.

## Switch interfaces

Use `wright --ui tui --resume` for a terminal session picker or `wright --ui cli --resume SESSION_ID` for a known checkpoint. To get an ID, open the session's menu in the sidebar and choose **Copy session ID**. In the TUI, `/language zh-CN` and `/language en` change the saved interface language. Ask for replies in your preferred language separately.

You do not have to close a session first. The sidebar marks sessions that run in another Wright as **Open elsewhere**, and opening one joins it. See [Continue in a terminal](getting-started.md#continue-in-a-terminal). Close a session there before you archive or delete it here.
