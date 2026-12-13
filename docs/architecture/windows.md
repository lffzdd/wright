# Windows 启动与文件锁

原生 Windows 的 CLI 帮助命令和 Web 服务可以启动：

```powershell
uv sync
uv run wright --help
uv run wright --no-open
```

配置、项目注册表和 ApplicationHost
统一使用 `wright.infrastructure.file_lock.FileLock`，通过 `portalocker`
获取操作系统级排他锁。项目代码不直接导入 `fcntl`。
长期记忆是 SQLite 数据库，由 SQLite 自己的文件锁处理并发。

- 存储写入等待其他进程释放锁，没有固定的等待超时。
- ApplicationHost 非阻塞获取锁，同一执行目录的第二个实例立即报错。
- 正常退出、异常退出和进程被终止后，操作系统释放锁。
- 获取失败或等待被中断时关闭文件句柄；释放后保留锁文件。
- 原有线程锁和临时文件加 `os.replace` 的写入方式继续使用。

Windows 不导入 iTerm 专用的 POSIX 终端驱动；macOS 的 `libproc`
推迟到进程管理功能实际使用时加载。

Windows 11 的 Shell 改用原生 PowerShell、低权限账户、受限令牌、WFP 和
Job Object，初始化前明确拒绝执行。首次运行 `uv run wright --sandbox-setup`
或在权限页初始化；`--sandbox-status` 查看状态，`--sandbox-cleanup` 清理。
日常命令不会自动请求管理员权限，也不会降级到无隔离进程。

Windows 尚未接入 Shell 出口代理：沙箱命令要么离线，要么经批准访问全部网络，
主机规则只约束 `web_fetch` 和 `http_request`。

三平台原生隔离 CI 全部通过之前，Shell 支持仍处于待验收状态。
完整权限语义、存储格式和验收入口见 [权限说明](permissions.md)。

`tests/test_file_lock.py` 验证真实进程互斥、等待释放、崩溃释放和异常清理。
`tests/test_startup.py` 在独立解释器中验证 CLI 帮助命令及 Web 首页响应，
使用临时 `WRIGHT_HOME`，不发起模型请求。

## Microsoft MXC 兼容性检查

在项目根目录使用 Node.js 24.24.0、uv 和 Git 运行以下命令。

```powershell
npm ci --prefix scripts/mxc
node scripts/mxc/probe.mjs
```

检查使用微软 SDK 的 ProcessContainer，在临时目录中验证读写、只读、禁止访问、
目录联接、回环网络开关、工具启动和进程树取消。它不会创建系统账户或调整系统目录权限。
回环测试只能验证本机通信，不能单独证明公网出口已隔离。SDK 报告可用也不能保证
PowerShell、Git 和 Node 能启动。检查失败时应保留具体失败项。

兼容性检查独立于 Wright 的执行后端。迁移前仍需运行原生隔离验收。
Windows Server 上的清理回归测试不能替代 Windows 11 的原生测试。
参考 [MXC 支持的系统版本](https://github.com/microsoft/mxc/blob/main/docs/backends/process-container/os-version-support.md)。
