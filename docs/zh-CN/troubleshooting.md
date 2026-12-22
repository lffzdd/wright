# 故障排查

[用户指南](README.md) · [English](../troubleshooting.md)

## 启动失败

- **找不到命令。** 运行 `uv tool list`。如果已安装 Wright，运行 `uv tool update-shell` 并重新打开终端。否则重新[安装](getting-started.md)。
- **没有弹出浏览器。** 运行 `wright --no-open`，在本机打开打印的网址。重启后使用新地址，请勿分享该链接。
- **目录被占用。** 检查是否已有活跃会话或无界面进程使用同一检出。正常关闭原进程，或选择独立[工作树](worktrees.md)。保留锁文件。

## 任务无法执行

- **没有可用模型或认证失败。** 检查厂商开关、接口地址、模型归属，再核对[凭据优先级](models.md)和 `--model` 参数。
- **Shell 不可用。** 运行 `wright --sandbox-status` 并按[初始化说明](permissions.md)处理。Windows 11 请检查 MXC 支持、Node.js 和 PowerShell。只有清理旧版账户时需要管理员权限。
- **定时任务没有执行。** 检查任务开关、[宿主进程](schedules.md)和原会话中的运行历史。

## 内容找不到

- **本地改动。** 隔离工作树从 `HEAD` 开始。动手修改前先核对会话目录。
- **模型请求。** 检查 [logging.request_days](configuration.md)。延长保留时间无法找回已过期的请求。
- **新技能或记忆。** 确认所属项目，新建会话。技能还要核对目录名与 [SKILL.md](skills.md) 里的名称是否一致。

反馈问题时，请附上操作系统、使用的界面、复现步骤和脱敏后的错误信息。从日志和截图中移除密钥、登录链接、私人提示词和源代码。
