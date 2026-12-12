# Wright

[![CI](https://github.com/lffzdd/wright/actions/workflows/ci.yml/badge.svg)](https://github.com/lffzdd/wright/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

[English](README.md) · 简体中文

**一个记住你的偏好、从工作中积累经验的开源编程 Agent。**

在终端或本地 Web 控制台里用 Wright 写代码。你可以查看每次模型请求，核对其中的项目约定和过往经验。

[快速开始](#快速开始) · [长期记忆](#长期记忆) · [功能演示](#功能演示) · [隐私与权限](#隐私与权限) · [用户指南](docs/zh-CN/README.md)

![Wright 在新会话中用 Decimal 处理金额，写入记住的邮箱地址前先请求批准](docs/assets/tour-memory.gif)

<sub>跨会话沿用项目约定，用 <code>Decimal</code> 处理金额。要把记住的邮箱写进 <code>AUTHORS</code> 时，Wright 会先请你确认。<a href="docs/assets/tour-memory.mp4">观看 MP4</a></sub>

> Wright 仍处于早期开发阶段，版本之间可能有不兼容的改动。

## 为什么用 Wright

- **复用经验。** 同一回合里先失败再成功时，Wright 可以从排查过程中提炼可复用的做法。
- **管理记忆。** 查看每条事实的来源，纠正它或让 Wright 遗忘它。
- **追溯回复。** 逐次查看模型调用中的提示词、工具、回复和 token 用量。
- **选择模型。** 支持 OpenAI、Anthropic、Google、DeepSeek、智谱、通义千问和[兼容接口](docs/zh-CN/models.md)。
- **并行开发。** 每个 Web 会话都可以使用独立的 Git 工作树，提交前可审阅差异。

## 快速开始

需要 Git、Python 3.10+ 和 [uv](https://docs.astral.sh/uv/)。

```bash
git clone https://github.com/lffzdd/wright.git
cd wright
uv tool install .
```

进入自己的项目目录，运行 `wright`。在 **设置 → 模型** 中填写 API Key 并选择模型。也可以[登录 ChatGPT](docs/zh-CN/models.md)。中文界面用 `wright --interface-language zh-CN` 启动。

| 命令 | 界面 |
|---|---|
| `wright` | `127.0.0.1` 上的 Web 控制台 |
| `wright --ui tui` | 终端界面 |
| `wright --ui cli` | 纯文本 REPL |
| `wright --ui headless` | 无界面运行[定时任务](docs/zh-CN/schedules.md) |

## 长期记忆

Wright 把一条项目约定、一次排查经历和一件答应要做的事分开记录。

| 类型 | 例子 |
|---|---|
| **事实**（Fact） | 这个项目用 `uv` 管理依赖。 |
| **情景**（Episode） | 上次直接运行 `pytest` 缺少依赖，改用 `uv run pytest` 后测试通过。 |
| **承诺**（Commitment） | 发布前提醒我补齐测试说明。 |

事实和承诺可以放在**全局、项目或个人话题**中。情景只保存在产生它的项目里。

> *插图占位 · 三类记忆与三种空间*

下次测试失败时，Wright 可以召回上次的排查经历，核对当前配置，再尝试那条命令。你可以查看一条事实是自己说的、Wright 推断的，还是来自工具。未经确认的外部事实不参与召回。

[记忆如何工作](docs/zh-CN/how-memory-works.md) · [查看、纠正或删除记忆](docs/zh-CN/memory.md)

## 功能演示

**查看模型请求。** 从失败的测试一路跟到修复，查看模型调用了哪些工具、收到了哪些测试结果。[观看 MP4](docs/assets/tour-context.mp4)

![逐次查看修复过程中的模型调用，包括系统提示、工具结果和回复](docs/assets/tour-context.gif)

**修复两个 bug 并跑通测试。** 这次使用 DeepSeek V4 Pro，用时 17 秒，花费 $0.006。[观看 MP4](docs/assets/demo.mp4)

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

会话保存在本机 `~/.wright` 下，模型请求默认保留 14 天。每次调用的上下文会发给你选择的模型厂商，可能包含代码、工具输出和[召回的记忆](docs/zh-CN/memory.md)。

Shell 命令默认在沙箱里运行。部分只读命令会自动执行，修改文件和联网通常需要[批准](docs/zh-CN/permissions.md)。

## 文档

[快速上手](docs/zh-CN/getting-started.md) · [用户指南](docs/zh-CN/README.md) · [配置参考](docs/zh-CN/configuration.md) · [故障排查](docs/zh-CN/troubleshooting.md)

[贡献指南](CONTRIBUTING.zh-CN.md) · [工程设计](docs/architecture/README.md) · [MIT 许可证](LICENSE)
