# 桌面 app

[用户指南](README.md) · [English](../desktop.md)

桌面 app 把 [Web 控制台](web-console.md)放进自己的窗口：双击就能用，不用先开终端。会话、设置和登录与网页、终端共用。

## 安装

从 [Releases](https://github.com/lffzdd/wright/releases) 下载对应的文件。里面已经带了运行 Wright 所需的一切，不用安装 Python。

| 系统 | 文件 |
|---|---|
| macOS（Apple 芯片） | `Wright-…-mac-arm64.dmg` |
| Windows 10 和 11（x64） | `Wright-…-win-x64.exe` |
| Linux（x64） | `Wright-…-linux-x86_64.AppImage` 或 `…-linux-amd64.deb` |

安装包没有签名时，系统第一次会拦下它：

- **macOS**：打开一次，再到 **系统设置 → 隐私与安全性** 点 **仍要打开**。
- **Windows**：在提示里点 **更多信息 → 仍要运行**。

## 更新

有新版本时，侧栏底部出现 **更新**，点它会打开 **设置 → 关于**。Windows 和 Linux 的 AppImage 在那里直接更新并重新打开。macOS 的安装包签名后也是这样，否则会打开下载页，下载后替换“应用程序”里的旧版。`.deb` 总是到下载页更新。

## 从源码构建

需要 Node.js 22 以上版本。在仓库里运行：

```bash
uv sync
```

```bash
cd desktop && npm ci && npm run app
```

构建出的 app 在 `desktop/release/` 下，可以拖进“应用程序”。它使用这个仓库里的 Wright，所以仓库不能移走；拉取新代码后重新打开 app 即可。

要打一个自带 Python 的安装包，运行 `npm run dist`。

## 打开项目

第一次打开时选一个项目文件夹，以后回到上次的项目。要换项目，用 **文件 → 打开文件夹**，或把文件夹拖到图标上。

app 使用你终端里的环境变量，所以命令和 API Key 与终端里一致。

## 关闭窗口和退出

关闭窗口后，工作照常继续。在 macOS 上点 Dock 图标回来，在 Windows 上点任务栏托盘里的图标。Linux 上关闭窗口就是退出。

退出时如果还有会话在工作，会问你：

- **后台继续**：app 关掉，工作接着做，下次打开时能看到。见[没有终端也继续工作](background.md)。Windows 上没有这一项。
- **停止并退出**：中断正在做的事，对话会保存。

如果 Wright 已经[在后台一直运行](background.md)，app 直接使用它，退出 app 不影响它。

## 通知和菜单栏

窗口不在最前面时，Wright 需要你回答或做完工作会发系统通知，点通知打开那个会话。Dock 图标上的数字是等你回答的会话数。菜单栏图标列出正在工作的会话。

`Ctrl+Option+W`（Windows 和 Linux 上是 `Ctrl+Alt+W`）在任何地方显示或隐藏窗口。通知和这个快捷键的开关，在 macOS 的 **Wright** 菜单、其他系统的 **文件** 菜单里。

## 在旁边看网站

在右侧面板点 **＋ → 页面**，输入网址，例如 `example.com`，网站就显示在对话旁边。可以前进、后退和登录，登录状态只留在这个 app 里，与 Wright 自己的页面分开。Agent 看不到这里打开的网站；要让它操作网页，见[用浏览器查看和操作页面](browser.md)。

本机的页面（例如 `localhost:3000`）和浏览器里一样，可以指着页面上的元素告诉 Agent 改哪里。

## 没能启动

窗口会显示 Wright 给出的错误和 **重试**。Wright 意外退出时会自动重新启动，没发出的文字还在；10 分钟内多次失败才会停下来提示。
