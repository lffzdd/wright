# 知识库

[用户指南](README.md) · [English](../knowledge.md)

把文档放进知识库，Agent 回答时会自己去查，并注明出处。

在 **设置 › 记忆与知识库 › 知识库** 里打开，或用 `wright --with-rag` 只为这一次运行打开。然后就可以问，例如「手册里对退款是怎么说的？」

## 添加资料

把文件或文件夹拖到页面上，或者点 **添加**：

- **选择文件**，或直接拖进来：Wright 会保存一份副本。
- **选择文件夹**：Wright 直接读取这个文件夹，以后里面的文件改了也能查到。
- **添加网址**：Wright 会保存这一页的副本。想要最新内容，在它的菜单里点 **重新获取**。

**本项目** 里的资料只在当前项目能查到，项目的 `docs` 和 `README.md` 会自动加入。**所有项目** 里的资料，在你的每个项目都能查到。

能读取 PDF、Word（`.docx`）、HTML、Markdown、代码和其他纯文本。扫描版 PDF 需要先有文字层。表格、幻灯片和旧的 `.doc` 文件暂不支持。用不了的资料会写明原因。

点开文件夹，可以查看加入了哪些文档。**未加入** 按原因列出其余的文件。

## 选择检索方式

- **关键词** 始终开启，只在本机进行。
- **向量** 能找到说法不同、意思相近的段落。资料和问题会发给模型的厂商。
- **重排** 把最相关的结果排到前面。问题和找到的段落会发给模型的厂商。

向量和重排默认关闭。打开开关后可以选择模型，在 **设置 › 模型 › 分配** 里也能换。打开之后，每次检索不会再询问。它们需要提供这类模型的厂商，例如 SiliconFlow，可以在 **设置 › 模型 › 服务商** 里添加。

页面底部的 **试搜** 显示 Agent 会查到什么，以及每一段是怎么找到的。

## 在终端里

```bash
wright knowledge add manuals/refunds.pdf
wright knowledge add https://example.com/handbook --all-projects
wright knowledge list
wright knowledge search 退款期限
wright knowledge remove manuals/refunds.pdf
```

在终端里添加的路径会直接读取，不复制。团队也可以把项目里的路径写进 [`knowledge.paths`](configuration.md)。
