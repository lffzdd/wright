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

名称必须和目录名一致。所有项目共用的技能放在 `~/.wright/skills/review-notes/SKILL.md`。同名时项目技能优先。新建会话，发送「用 review-notes 检查发布说明」，在时间线中确认技能加载情况。更多参考见[技能示例](../../examples/skills/)。

## 查找文档片段

运行 `wright --with-rag`，为本次运行开启文档检索。试着问「在知识库中搜索安装步骤并注明来源文件」。默认索引 `docs/` 和 `README.md`。可以用 [knowledge.paths](configuration.md) 指定项目内的文件和目录。隐藏目录、过大文件和二进制文件可能被跳过。扫描版 PDF 需要先有文字层。
