# Knowledge base

[User guide](README.md) · [简体中文](zh-CN/knowledge.md)

Put documents in the knowledge base, and the agent looks things up in them and names the source.

Turn it on in **Settings › Memory & knowledge › Knowledge**, or for one run with `wright --with-rag`. Then ask, for example, *“What does the manual say about refunds?”*

## Add documents

Drop files or folders on the page, or use **Add**:

- **Choose files**, or drop them: Wright keeps a copy.
- **Choose a folder**: Wright reads the folder where it is, so later changes to its files are found too.
- **Add a web page**: Wright keeps a copy of that one page. Use **Fetch again** in its menu for the newest text.

**This project** holds documents found only in the open project. Its `docs` folder and `README.md` are there by themselves. **All projects** holds documents that every project of yours finds.

PDF, Word (`.docx`), HTML, Markdown, code and other plain text can be read. A scanned PDF needs a text layer. Spreadsheets, slides and old `.doc` files are not supported yet. A source that cannot be used says why.

Click a folder to see which documents it brings in. **Left out** lists the other files by reason.

## Choose how it searches

- **Keywords** are always on and stay on your computer.
- **Vectors** also find passages that say the same in other words. Your documents and questions are sent to the provider of the model.
- **Rerank** puts the most relevant results first. Your questions and the passages found are sent to its provider.

Vectors and rerank are off until you turn them on. Then you can choose the model, here or in **Settings › Models › Assignment**, and Wright does not ask before each search. They need a provider that has such models, such as SiliconFlow; add one in **Settings › Models › Providers**.

**Try a search** at the bottom of the page shows what the agent would find, and how each passage was found.

## In the terminal

```bash
wright knowledge add manuals/refunds.pdf
wright knowledge add https://example.com/handbook --all-projects
wright knowledge list
wright knowledge search refund period
wright knowledge remove manuals/refunds.pdf
```

A path added in the terminal is read where it is. A team can also list paths of the project in [`knowledge.paths`](configuration.md).
