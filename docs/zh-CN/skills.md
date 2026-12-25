# 技能与文档检索

[用户指南](README.md) · [English](../skills.md)

## 教给 Wright 一套可复用流程

在项目中创建 `.wright/skills/review-notes/SKILL.md`，写入以下内容。

```markdown
---
name: review-notes
description: 检查发布说明中是否缺少升级步骤。
---

对照 README 检查发布说明，列出缺失的升级步骤并注明文件，不要修改文件。
```

名称必须和目录名一致。所有项目共用的技能放在 `~/.wright/skills/review-notes/SKILL.md`。同名时项目技能优先。技能可以附带文件，例如 `references/style.md` 或 `scripts/check.sh`，在正文里写明即可。Wright 读取它们不用批准，也不会改动 `~/.wright/skills` 里的文件。新建会话，发送「用 review-notes 检查发布说明」，在时间线中确认技能加载情况。更多参考见[技能示例](../../examples/skills/)。

仓库里为其他编程 Agent 准备的技能也能直接用：`.claude/skills` 和 `.agents/skills` 里的技能，以及 `.claude/commands` 里的命令。同名时以 `.wright/skills` 里的为准。`.claude` 里的钩子和设置不会生效。

## 按名称运行技能

在 Web 控制台或终端里输入 `/`，从列表中选一个技能；也可以直接输入 `/review-notes`，后面写上要处理的内容。Wright 自带四个：

- `/review` 检查未提交的改动里有没有 bug，也可以指定分支、提交或路径，例如 `/review main...HEAD`。它只报告问题，不改文件。
- `/init` 为项目生成 [AGENTS.md](configuration.md)，已有的话就在原文件上改进。写入前 Wright 会先问你。在脚本里要把意思写明，写入才不会被拒绝：`/init 创建 AGENTS.md`。
- `/commit` 按项目的提交信息风格提交已完成的改动。它会留下无关文件和疑似密钥的内容，也不会推送。后面可以加说明，例如 `/commit 工单 WID-17`。如果你已经暂存了文件，它只提交这些。
- `/pr` 推送当前分支，并用 [`gh`](https://cli.github.com/) 按项目模板创建 GitHub 拉取请求。分支已有打开的拉取请求时，只把新提交推上去。未提交的改动默认不动，需要时写明：`/pr 先提交，建成草稿`。

命令在[沙箱](permissions.md#命令在哪里运行)里运行，沙箱看不到你自己的 Git 和 GitHub 配置：

- 如果 `/commit` 提示作者未知，运行一次 `git config --global user.name "你的名字"` 和 `git config --global user.email "you@example.com"`。沙箱里的命令只能看到 Git 配置中的姓名和邮箱。
- `/pr` 照常可用。推送和创建拉取请求需要你批准，之后由 Wright 自己[在沙箱外完成](permissions.md#推送和拉取请求)。

在[脚本](scripting.md)里，`/commit` 需要加 `--permission-mode bypass` 或 `auto`。`/pr` 也一样，除非你已为这个仓库保存过许可；用 `auto` 时还要审查模型放行。

想改流程，就在项目或 `~/.wright/skills` 里放一个同名技能。想隐藏，就在 **设置 › 工具** 或 Skills 页面中关掉。

## 在浏览器里管理技能

网页控制台侧栏的 **Skills** 列出项目能用的全部技能，包括[插件](plugins.md)带来的。旁边的开关只在本项目中关闭它。点名称可以查看它的 `SKILL.md`，自己的技能可以直接修改。**复制并修改** 会把 Wright 自带的技能复制到 `~/.wright/skills`，之后随意改。加载失败的技能也会列出，并写明原因，可以当场修好。删除技能会删掉它的整个文件夹。

## 查找文档片段

运行 `wright --with-rag`，为本次运行开启文档检索。试着问「在知识库中搜索安装步骤并注明来源文件」。默认索引 `docs/` 和 `README.md`。可以用 [knowledge.paths](configuration.md) 指定项目内的文件和目录。隐藏目录、过大文件和二进制文件可能被跳过。扫描版 PDF 需要先有文字层。
