# 在编辑器中使用 Wright

[用户指南](README.md) · [English](../editors.md)

支持 [Agent Client Protocol](https://agentclientprotocol.com)（ACP）的编辑器可以在自己的 Agent 面板里使用 Wright。请先[安装 Wright 并配置模型](getting-started.md)。

## Zed

打开 **Agent Settings → External Agents → Add Agent → Add Custom Agent**，加入：

```json
{
  "agent_servers": {
    "Wright": {
      "type": "custom",
      "command": "wright",
      "args": ["--ui", "acp"],
      "env": {}
    }
  }
}
```

编辑器找不到 `wright` 时，改用 `which wright` 输出的完整路径。其他支持 ACP 的编辑器使用同样的命令和参数。在 `args` 里加 `--model 厂商/模型` 可以指定初始模型。

## 支持的功能

- 流式显示回答和思考，工具调用附带文件位置和差异，显示计划，可以停止。
- 在编辑器里审批：允许一次、本会话允许或拒绝。关掉询问等于拒绝。对整个项目生效的规则在 [Web 控制台](web-console.md)管理。
- 切换 Agent、计划、问答模式，以及审批方式、模型和思考强度。回合进行中也可以切换模式，从下一回合开始生效；模型和思考强度要等回合结束再换。
- 打开项目的历史会话，使用图片、附加文件、已启用的技能，以及编辑器里配置的 MCP 服务器。
- 输入 `/help` 查看可用命令。例如 `/tasks` 查看或停止后台命令，`/diff` 查看本会话的改动，`/context` 查看上下文用量，`/compact` 压缩对话。

命令和编辑都由 Wright 执行，沿用原有的[审批与 Shell 隔离](permissions.md)。Wright 从磁盘读取文件，所以请先保存修改。关闭编辑器会停止正在运行的命令。[定时任务](schedules.md)不会在编辑器里运行。

已在 Web 控制台或终端里打开的会话，可以同时在编辑器里打开，反过来也一样。两边显示同样的对话，审批在哪边回答都可以。

## 遇到问题

日志在 `~/.wright/logs/wright.log`。还没有配置模型时，先运行一次 `wright`，在 **设置 → 模型** 中添加。
