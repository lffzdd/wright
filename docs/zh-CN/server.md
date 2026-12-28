# 在服务器上运行 Wright

[用户指南](README.md) · [English](../server.md)

把 Wright 装在一直开机的服务器上，自己的电脑关机后任务也会继续。可以从电脑或手机打开它。

服务器需要带 systemd 的 Linux，以及一个能用 `ssh` 登录的账号。

## 设置服务器

在服务器上运行：

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
~/.local/bin/uv tool install git+https://github.com/lffzdd/wright
sudo apt install git bubblewrap ripgrep
wright background boot on
wright --doctor
```

`boot on` 让 Wright 开机就启动，不用等人登录，退出登录后也继续运行。如果系统还不允许，它会给出需要先运行的那条命令。

`wright --doctor` 会说明还缺什么。Ubuntu 24.04 及以后的版本要先允许沙箱运行，命令会显示在那里。

## 从电脑打开

自己的电脑上也装好 Wright，然后运行：

```bash
wright connect me@server
```

浏览器会打开服务器上的网页控制台。也可以用 `~/.ssh/config` 里的名字。按 `Ctrl+C` 断开，服务器上的工作会继续。网络中断或服务器重启后，它会自己重新连上。

所有内容都走 SSH：服务器不开放任何端口，能用你的账号登录服务器的人才能使用。

## 模型、项目和 Git

在刚打开的控制台里：

- **模型：** 和在自己电脑上一样，在**设置 → 模型**里设置。Key 保存在服务器的 `~/.wright/.env`，只有你在那里的账号能读。通过 `wright connect` 也能用 ChatGPT 登录。
- **项目：** 在项目菜单里选**添加项目**，选一个服务器上的文件夹，或把 Git 仓库克隆进去。
- **Git：** 私有仓库需要在服务器上登录。在控制台里打开终端，运行 `gh auth login`，或添加 SSH 密钥。提交用的名字也在那里设置：`git config --global user.name` 和 `user.email`。

## 从手机打开

先架一个[中继](phone.md)，可以就放在这台服务器上。然后在服务器的控制台里打开**设置 → 通用 → 手机**，配对手机。

## 重启之后

控制台随系统启动，并重新打开之前在工作的会话。被打断的回合会标出来，不会重做；排队的消息和[定时任务](schedules.md)会继续。

## 更新

```bash
uv tool upgrade wright
wright background start
```

第二条命令会在控制台空闲后换成新版本。

## 安全

Agent 在服务器上能做的事，和你在那里的账号一样多。请用单独的账号，不要用 `root`；它的 Git 登录只给需要的仓库。
