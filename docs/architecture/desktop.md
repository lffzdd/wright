# 桌面 app

`desktop/` 是一个 Electron 外壳。它启动 Wright、显示 Web 控制台，再加上网页做不到的几件事：Dock、菜单栏、系统通知、全局快捷键。界面和业务都在 Web 控制台和 Python 里，不要搬进外壳。

## 外壳知道的全部接口

后端以后可能换语言，所以外壳只依赖下面几条：

| 接口 | 约定 |
|---|---|
| 启动命令 | `… --ui web --no-open --desktop --web-port P [--workspace 文件夹]`，命令本身来自 `runtime.ts` |
| 地址 | 标准输出里的 `Wright Web: URL`，带可重复使用的登录口令 |
| 退出码 3 | 还没有任何项目，外壳请用户选文件夹 |
| 退出码 0 且打印过地址 | 已有控制台在运行，外壳接入它，不拥有它 |
| 标准输入 | 关闭表示 app 走了，后端有序结束；先写一行 `leave` 表示在后台继续 |
| `POST /api/v1/desktop/look` | 正在运行的会话、要通知的事、界面语言 |

标准输入就是生命线：app 崩溃或被强制结束时系统也会关闭它，后端不会变成孤儿进程。后端实现在 `interfaces/background/desktop_line.py` 和 `interfaces/web/desktop_routes.py`。

## 行为

- **端口固定。** 网页在 `localStorage` 里存的内容跟着来源走，所以端口记在 `desktop.json`，被占用时才换。
- **环境变量来自登录 Shell。** 从 Dock 启动的程序拿不到终端的 `PATH`，`environment.ts` 运行一次登录 Shell 读取；读不到就用 app 自己的。
- **崩溃后重启。** 地址只有片段不同，页面收到后重新登录，不刷新，输入的文字还在。10 分钟内失败 5 次就停下来显示日志。
- **接入的控制台不归 app 管。** 退出时不询问、不结束它。它消失时（连续三次没有回应）app 自己启动一个。
- **通知由外壳发。** 每 3 秒查询一次；网页的通知权限被拒绝，避免重复。窗口在最前面时不发。

## 页面的权限

页面在沙盒里运行，没有 Node。`preload.ts` 只给它平台名、系统的文件夹窗口、重试和全屏状态。窗口不能离开控制台的来源，其他链接交给系统浏览器。只有这个来源可以用剪贴板和麦克风。

页面用 `html[data-desktop]` 识别桌面窗口，样式集中在 `web/src/styles/desktop.css`。

## 网站

右侧面板里的网站用 `<webview>` 显示，因为多数网站不允许放进普通框架。`website.ts` 在挂载前检查：只能用 `persist:browser` 分区、只能是 http 或 https，没有 Node、没有 preload。这个分区和 Wright 的页面不共用 Cookie，摄像头、位置和通知等权限一律拒绝。登录弹窗可以打开，标题固定显示域名。

本机页面仍走 `page_proxy.py`，因为“指给 Agent 看”需要在页面里加脚本。

## 测试

在 `desktop/` 下运行 `npm test`（不需要窗口）和 `npm run test:e2e`（真实的 app、真实的 Wright、脚本化的模型）。
