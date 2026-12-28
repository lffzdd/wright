# 没有终端也继续工作

[用户指南](README.md) · [English](../background.md)

在 macOS 和 Linux 上，关掉窗口不会中断工作。Windows 上暂不支持，Wright 仍随控制台一起结束。

## 关掉终端

Wright 工作时直接关掉窗口，它会把这一轮做完。需要审批时会等你回来。

用 `/exit` 离开而工作还没做完时，Wright 会问你：在后台继续、停止，还是留下。输入 `/background`（`/bg`）则马上离开。

回来时，在项目里运行 `wright` 后用 `/resume` 打开那个会话，或在网页里打开，也可以用离开时显示的编号：

```bash
wright background attach SESSION_ID
```

后台的会话做完工作后自己结束，对话会保存。Wright 启动的服务会随它结束；只剩其他命令在运行时，最多再等一小时。

## 直接在后台开始任务

```bash
wright --bg "运行测试，修好失败的部分"
```

## 查看和停止

```bash
wright background
```

列出本机正在运行的会话，不管有没有终端，并标出哪些在等你答复。

```bash
wright background stop SESSION_ID
```

停止一个会话。不写编号则停止后台的全部工作，定时任务也会等你再次启动 Wright。`wright background logs` 显示日志的末尾。

## 让网页控制台一直运行

关掉启动控制台的终端后，网页照常使用。再次运行 `wright` 会打开同一个控制台。没有页面、工作和定时任务时，它 10 分钟后结束。在终端里按 Ctrl+C 会马上结束它。

要让它一直运行，打开 **设置 → 通用 → 一直在后台运行**，或运行：

```bash
wright background start
```

它会执行所有项目的[定时任务](schedules.md)。崩溃后会重新启动，并打开当时正在工作的会话：被打断的那一轮不会重做，排队的消息继续执行。更新 Wright 后再运行这条命令，旧的控制台会在空闲时换成新版本。

同一页的 **登录电脑时自动启动**，或 `wright background login on`，会让它随电脑启动。macOS 上写入 LaunchAgent，Linux 上写入 systemd 用户服务。

关掉项目里最后一个 Wright 时，如果项目有定时任务，后台控制台会自动启动；用 `wright background stop` 停止过则不会。

## 关闭这个功能

关掉 **设置 → 通用 → 关掉终端后继续运行**，或设置 `WRIGHT_SESSION_KEEP_RUNNING=false`，Wright 就会随终端一起结束。
