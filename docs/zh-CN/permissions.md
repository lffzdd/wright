# 审批与 Shell 隔离

[用户指南](README.md) · [English](../permissions.md)

Wright 在修改文件、运行可能有副作用的命令或联网之前会先问你。本页说明你批准的是什么，以及怎样调整默认设置。

## 审批一次操作

审批卡会列出文件或命令、执行目录，以及是否需要联网。然后选择这次批准管多大范围：

- **允许一次**：只放行这一个操作。
- **本会话**：本会话里同类操作不再询问，恢复会话后仍然有效。编辑文件时可以选一个目录，比如整个 `src/`。
- **本项目**：在 **更多选项** 里，同一项目的其他会话和工作树也适用。

允许 `python` 这类程序带任意参数运行，就等于允许它执行任意脚本。能批准具体命令时，尽量批准具体命令。

![审批卡中对比 src/calc.py 的修改内容，选择允许一次或授权本会话修改整个 src 目录](../assets/guides/permissions.zh.png)

## 选择哪些操作不用询问

在 **设置 → 权限** 里选择新会话的默认值。输入框下方的选择器可以改当前会话。

| 设置 | 不用询问 | 仍会询问 |
|---|---|---|
| **改动前先问我**（`default`） | 读取项目文件；`ls`、`grep`、`git status` 这类沙箱只读命令 | 编辑文件、其他命令、联网 |
| **自动批准文件编辑**（`acceptEdits`） | 以上各项，加上项目内的文件编辑 | 命令和联网 |
| **自动批准项目内编辑和沙箱命令**（`bypass`） | 以上各项，加上沙箱命令 | 在你本机系统上运行的命令，以及 `rm`、`sudo`、`git push` |

把沙箱会话切换到最后一档时，也会允许本会话联网。可以在会话的权限页撤销。你在 **设置 → 权限** 里添加的规则，比如「运行 `terraform destroy` 前总要询问」，在任何一档下都生效。

## 命令在哪里运行

命令默认在**沙箱**里运行。沙箱里的命令只能修改项目和你批准过的目录里的文件，联网也要你批准。切到**宿主**模式后，命令以你自己账户的权限访问文件和网络，所以每条宿主命令都需要批准。[工作树](worktrees.md)能把改动和当前检出分开，但它不是安全边界。

如果某次工具调用会把[个人记忆](how-memory-works.md#哪些信息可能离开本机)写进文件、提交或网络请求，Wright 会先问你。放行前请看一眼预览。

## 确认沙箱可用

运行 `wright --sandbox-status`。在[支持 MXC ProcessContainer 的 Windows 11](https://github.com/microsoft/mxc/blob/main/docs/backends/process-container/os-version-support.md) 上，ARM64 需要 PowerShell 7，x64 优先使用 PowerShell 7，未安装时可使用通过初始化检查的 Windows PowerShell 5.1。准备带 npm 的 Node.js 24.21 以上的 24.x 版本或 26.8 及以上版本。运行 `wright --sandbox-setup` 安装微软 SDK 并检查 PowerShell。旧版沙箱账户请先用 `wright --sandbox-cleanup` 清理。初始化成功前，命令无法运行。在 Windows 上允许沙箱联网会开放全部网络。其他问题见[故障排查](troubleshooting.md)。
