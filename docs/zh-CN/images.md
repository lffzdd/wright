# 生成和修改图片

[用户指南](README.md) · [English](../images.md)

选好图片模型后，Wright 可以为项目画图，也可以修改已有的图片。

## 选择图片模型

### 使用本机 CLI 的登录账号

在运行 Wright 的电脑上安装 Codex CLI 或 Antigravity CLI，并分别用 `codex login` 或 `agy login` 登录。进入 **设置 → 模型 → 分配 → 图片模型**，在 **本机 CLI 账号** 下选择对应工具。也可以执行以下任意一条命令。

```text
/settings set images.model cli/codex
/settings set images.model cli/agy
```

每次请求都会启动独立的本机程序，使用该程序自己的账号和网络连接。Wright 会传递描述和指定的参考图，在临时目录中工作，再将图片导入会话。只有选中可信的本机 CLI 和配置时才使用此方式。CLI 自身可能保留会话和图片。用量记录中的套餐 Token 来自 CLI，不代表剩余额度。

可以要求透明背景，请保存为 PNG 或 WebP。宽高比和透明度由服务商决定。失败时不会自动重试或切换到 API。中途取消无法保证服务商退还已消耗的额度。

### 使用 API

1. 在 **设置 → 模型 → 服务商** 中连接一家提供图片模型的厂商，填好 Key。支持 OpenAI（以及兼容它格式的服务）、Google、阿里和硅基流动。
2. 在 **分配** 里选择 **图片模型**。列表里没有时，选 **手动填写模型名…**。
3. 有的模型可以选 **图片质量**。质量越高越慢，费用也越高。

在 Wright 中直接登录 ChatGPT 不会为图片 API 授权。使用订阅请选上面的 CLI。

也可以用命令设置 `images.model`，写成 `厂商/模型`，例如 `/settings set images.model siliconflow/Kwai-Kolors/Kolors`。

## 提出要求

> 给 README 画一张横幅：清晨的灯塔，扁平配色。存到 `assets/banner.png`。

> 把 `assets/banner.png` 改成下雪的样子，其他地方不变。

图片会显示在对话里，写明文件名时才会存进项目。也可以在消息里附上一张图片，让 Wright 修改。

每家厂商支持的尺寸不同，Wright 会选最接近的一种，所以结果可能比你要的略宽或略高。

## 费用和审批

图片描述，以及要修改的图片，会发给图片模型的厂商。多数厂商按张收费，Wright 会记录厂商返回的用量。默认模式下，Wright 会先问你；如果已经允许自动修改项目文件，通过已选 API 生成图片也不再询问。CLI 另按外部程序和联网操作审批。
