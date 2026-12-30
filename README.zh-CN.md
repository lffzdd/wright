# Wright

[![CI](https://github.com/lffzdd/wright/actions/workflows/ci.yml/badge.svg)](https://github.com/lffzdd/wright/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

[English](README.md) · 简体中文

**一个能记住项目约定，也能展示工作过程的开源编程 Agent。**

在终端或本地 Web 控制台里用 Wright 写代码。新开会话也能沿用之前的约定。想知道某条回复是怎么来的，可以查看模型收到的指令、记忆和工具结果。

[快速开始](#快速开始) · [长期记忆](#长期记忆) · [功能演示](#功能演示) · [隐私与权限](#隐私与权限) · [用户指南](docs/zh-CN/README.md)

![Wright 在新会话中用 Decimal 处理金额，推送记住的邮箱地址前先请求批准](docs/assets/tour-memory.gif)

<sub>新会话里，Wright 记得用 <code>Decimal</code> 处理金额。推送的内容里带有保存的邮箱地址时，它会先请你确认。<a href="docs/assets/tour-memory.mp4">观看完整演示（71 秒）</a></sub>

> Wright 仍处于早期开发阶段，版本之间可能有不兼容的改动。

## 为什么用 Wright

- **复用排查经验。** 解决问题后，Wright 可以记下哪些方法失败了、最后哪一步奏效了。
- **决定记住什么。** 查看一条约定的来源，纠正它，或让 Wright 忘掉它。
- **核对回复。** 查看每次模型调用的提示词、工具结果和 token 用量。
- **选择模型。** 支持 OpenAI、Anthropic、Google、DeepSeek、智谱、通义千问和[兼容接口](docs/zh-CN/models.md)。
- **并行开发。** 每个 Web 会话都可以使用独立的 Git 工作树，提交前可审阅差异。

## 快速开始

需要 Git、Python 3.10+ 和 [uv](https://docs.astral.sh/uv/)。

```bash
uv tool install git+https://github.com/lffzdd/wright
```

以后更新运行 `wright update`。退回旧版和卸载见[快速开始](docs/zh-CN/getting-started.md#更新或卸载-wright)。

之前用 Claude Code 或 Codex？运行 `wright import` 可以[导入设置和近期会话](docs/zh-CN/import.md)。

进入自己的项目目录，运行 `wright --interface-language zh-CN` 打开中文 Web 控制台。在 **设置 → 模型** 中填写 API Key 并选择模型，也可以[登录 ChatGPT](docs/zh-CN/models.md)。只想用终端时，按[这几步](docs/zh-CN/getting-started.md#只用终端)操作。

新建会话，让 Wright 找出项目的测试命令。

> 这个项目怎么跑测试？请列出你参考的文件，不要修改任何内容。

点击回复下方的 **查看模型请求**，核对模型实际看到了哪些文件。接着可以试试[在新会话里验证一条项目约定](docs/zh-CN/memory.md)。

| 命令 | 界面 |
|---|---|
| `wright` | `127.0.0.1` 上的 Web 控制台 |
| `wright "…"` | Web 控制台，打开后马上执行这个任务 |
| [桌面 app](docs/zh-CN/desktop.md) | 有自己窗口的 Web 控制台 |
| `wright --ui tui` | 终端界面 |
| `wright --ui cli` | 纯文本 REPL |
| `wright -p "…"` | 执行[一个任务](docs/zh-CN/scripting.md)后退出，也有 [GitHub Action](docs/zh-CN/github-action.md) |
| `wright --ui acp` | 在 Zed 等[编辑器](docs/zh-CN/editors.md)里使用 |
| `wright --bg "任务"` | [没有终端也继续](docs/zh-CN/background.md)的任务 |
| `wright remote pair` | [手机](docs/zh-CN/phone.md)，经过你自己的转接服务器 |
| `wright --ui headless` | 无界面运行[定时任务](docs/zh-CN/schedules.md) |

## 长期记忆

新开会话问一句「上次怎么跑通测试的？」，Wright 能查到当时试过什么。它会记住两种东西。

![四样东西：要遵守的、供参考的、没做完的事和经历。](docs/assets/memory/types.zh-CN.svg)

每条记忆都属于一个空间。经历只留在产生它的项目里。

![三个空间：全局、项目和个人话题。都可以有要遵守的、供参考的和没做完的事，项目和话题里还有经历。](docs/assets/memory/spaces.zh-CN.svg)

每条事实都标明是你说的还是 Wright 推断的。从工具输出里记下的事实，要等你确认后才会使用。

[记忆如何工作](docs/zh-CN/how-memory-works.md) · [查看、纠正或删除记忆](docs/zh-CN/memory.md)

## 功能演示

**查看模型请求。** 逐次回看一次修复中的模型调用，查看模型每次收到了什么。[观看 MP4](docs/assets/tour-context.mp4)

![逐次查看修复过程中的模型调用，包括系统提示、工具结果和回复](docs/assets/tour-context.gif)

**修复两个 bug 并跑通测试。** 这次通过 ChatGPT 套餐使用 gpt-6-luna，用时 22 秒。[观看 MP4](docs/assets/demo.mp4)

![Wright 在 Web 控制台里修复两个 bug 并跑通测试](docs/assets/demo.gif)

<details>
<summary>更多演示 · 工作树、会话分叉、审批、子 Agent、定时任务和终端界面</summary>

<table>
  <tr>
    <td width="50%"><a href="docs/assets/tour-parallel.mp4"><img src="docs/assets/tour-parallel.png" alt="在独立的 worktree 里并行开发"></a></td>
    <td width="50%"><a href="docs/assets/tour-fork.mp4"><img src="docs/assets/tour-fork.png" alt="分叉会话或编辑之前的消息"></a></td>
  </tr>
  <tr>
    <td align="center"><sub>在独立的 worktree 里并行开发 · <a href="docs/assets/tour-parallel.mp4">MP4</a></sub></td>
    <td align="center"><sub>分叉会话或编辑之前的消息 · <a href="docs/assets/tour-fork.mp4">MP4</a></sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/web-approval.png" alt="改文件前请求批准"></td>
    <td width="50%"><img src="docs/assets/subagents.png" alt="两个子 Agent 并行审查代码"></td>
  </tr>
  <tr>
    <td align="center"><sub>批准前查看文件改动</sub></td>
    <td align="center"><sub>子 Agent 并行工作</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/schedules.png" alt="定时任务页面里的每日测试"></td>
    <td width="50%"><img src="docs/assets/tui.png" alt="同一个会话在终端界面里"></td>
  </tr>
  <tr>
    <td align="center"><sub>定时任务</sub></td>
    <td align="center"><sub>同一个会话在终端界面里</sub></td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/assets/web-zh.png" alt="中文界面"></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><sub>支持中文界面：设置 → 界面语言，或 <code>--interface-language zh-CN</code></sub></td>
  </tr>
</table>

</details>

## 隐私与权限

会话保存在本机 `~/.wright` 下，模型请求默认保留 14 天。每次调用的上下文会发给你选择的模型厂商，可能包含代码、工具输出和[召回的记忆](docs/zh-CN/how-memory-works.md#哪些信息可能离开本机)。

Shell 命令默认在沙箱里运行。项目内的编辑和沙箱命令直接执行；联网和修改项目外的内容通常需要[批准](docs/zh-CN/permissions.md)。

## 文档

[快速上手](docs/zh-CN/getting-started.md) · [用户指南](docs/zh-CN/README.md) · [配置参考](docs/zh-CN/configuration.md) · [故障排查](docs/zh-CN/troubleshooting.md)

[贡献指南](CONTRIBUTING.zh-CN.md) · [工程设计](docs/architecture/README.md) · [MIT 许可证](LICENSE)
