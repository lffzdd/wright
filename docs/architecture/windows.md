# Windows 启动与文件锁

原生 Windows 的 CLI 帮助命令和 Web 服务可以启动：

```powershell
uv sync
uv run wright --help
uv run wright --no-open
```

配置、项目注册表和 ApplicationHost
统一使用 `wright.core.file_lock.FileLock`，通过 `portalocker`
获取操作系统级排他锁。项目代码不直接导入 `fcntl`。
长期记忆是 SQLite 数据库，由 SQLite 自己的文件锁处理并发。

- 存储写入等待其他进程释放锁，没有固定的等待超时。
- ApplicationHost 非阻塞获取锁，同一执行目录的第二个实例待命，持有者退出后接手。
- 正常退出、异常退出和进程被终止后，操作系统释放锁。
- 获取失败或等待被中断时关闭文件句柄；释放后保留锁文件。
- 原有线程锁和临时文件加 `os.replace` 的写入方式继续使用。别的进程正在读的文件不能删除或替换，会被其他进程频繁读取的记录（如会话拥有者）用 `core/open_files.py` 的 `once_free` 短暂重试；正在被替换的文件打开时也会被拒绝，读作品文件同样用它。

进程之间用命名管道连接（`infrastructure/ipc/windows.py`）：访问列表只含当前用户，拒绝远程客户端，两端核对对方进程的用户。
系统调用集中在 `PipeSystem`，规则由假的 `PipeSystem` 在任何系统上测试；真实管道只能在 Windows 上验证。

Windows 不导入 iTerm 专用的 POSIX 终端驱动；macOS 的 `libproc`
推迟到进程管理功能实际使用时加载。

Windows 11 的沙箱命令使用 Microsoft MXC ProcessContainer。执行前用
`wright --sandbox-setup` 安装锁定版本的 SDK 并实际启动 PowerShell。需要支持
ProcessContainer 的 Windows 11、npm、Node.js 24.21+（24 系列）或 26.8+
以及 PowerShell。ARM64 需要 PowerShell 7，即使 Python 通过 x64 模拟运行也一样。
x64 优先使用 PowerShell 7，未安装时可以使用通过初始化检查的 Windows PowerShell 5.1。
ARM64 兼容性检查仍运行 5.1 探测，仅作诊断。初始化按用户安装在
`WRIGHT_HOME/sandbox/windows/mxc`，不改系统目录 ACL、不创建本地账户。
旧安装需先运行 `wright --sandbox-cleanup`，仅清理旧账户、WFP 和 ACL 时需要管理员权限。

每条命令通过独立的 Node 进程调用 SDK，使用受限的环境变量和命令专用的临时目录。
控制进程关闭输入管道会取消容器内进程树。控制台程序可能需要初始化 USER32，
所以允许容器内独立桌面初始化，关闭剪贴板、输入注入、桌面控制和系统设置。
SDK、工具路径或隔离能力不可用时拒绝执行，不降级到无隔离进程。

初始化不改 Windows 目录或 Program Files 根目录的 ACL。注册表只对已有的计算机和默认用户 PowerShell 策略项授予运行时 SID 读取权限，清理时撤销，不写入策略值。
只为 Python、Git、Node 和 PowerShell 的安装目录配置运行时读执行权限。
沙箱里的命令不以用户的账户运行，Git 会把用户的仓库当成别人的而拒绝，所以命令的环境里带 `safe.directory=*`；命令和钩子能碰到什么仍由沙箱决定。
受限令牌额外识别系统向 Restricted Code（`S-1-5-12`）开放的资源，仍需通过低权限账户的访问检查。
低权限账户只需读取专用 `runner/`
目录中的启动脚本和绑定模块，无需列出存放凭据和状态的父目录。

Windows 尚未接入 Shell 出口代理：沙箱命令要么离线，要么经批准访问全部网络，
主机规则只约束 `web_fetch`。

CI 在 Windows 11 ARM64 上安装 SDK、启动 PowerShell 7 并运行原生隔离测试。x64 Windows 11
没有对应的 CI 机器，仍需人工验证。
完整权限语义、存储格式和验收入口见 [权限说明](permissions.md)。

`tests/test_file_lock.py` 验证真实进程互斥、等待释放、崩溃释放和异常清理。
`tests/test_startup.py` 在独立解释器中验证 CLI 帮助命令及 Web 首页响应，
使用临时 `WRIGHT_HOME`，不发起模型请求。

## Microsoft MXC 兼容性检查

在项目根目录使用 Node.js 24.24.0、uv 和 Git 运行以下命令。

```powershell
npm ci --prefix src/wright/infrastructure/runtime/mxc
node src/wright/infrastructure/runtime/mxc/probe.mjs
```

检查使用微软 SDK 的 ProcessContainer，在临时目录中验证读写、只读、禁止访问、
目录联接、回环网络开关、工具启动和进程树取消。它不会创建系统账户或调整系统目录权限。
回环测试只能验证本机通信，不能单独证明公网出口已隔离。SDK 报告可用也不能保证
PowerShell、Git 和 Node 能启动。检查失败时应保留具体失败项。

兼容性检查独立于 Wright 的执行后端，仍需运行原生隔离验收。
Windows Server 上的清理回归测试不能替代 Windows 11 的原生测试。
参考 [MXC 支持的系统版本](https://github.com/microsoft/mxc/blob/main/docs/backends/process-container/os-version-support.md)。
