# 模型与厂商

[用户指南](README.md) · [English](../models.md)

## 连接模型厂商

在 **设置 → 模型** 中启用厂商，填写 API Key，选择默认模型。通义千问还需要填写自己工作空间的接口地址。列表里找不到模型时，可以在对应厂商下手动添加准确的模型 ID。新建会话，发一个简短问题验证连接。这次请求可能产生费用。

### Key 存在哪里

Wright 把 Key 存进系统钥匙串：macOS 用“钥匙串”，Windows 用“凭据管理器”，Linux 桌面用 Secret Service。没有钥匙串时（例如服务器），存进 `~/.wright/.env`，只有你的账号能读。每家厂商旁边会写明它的 Key 存在哪里。

以前存下的 Key，可以在 **设置 → 模型 → Key 存放** 里点 **搬进钥匙串**。从钥匙串读回来确认一致后，才会从文件里删掉。搬移失败时，Key 留在原处，照常使用。只想用文件的话，把 **Key 存在哪里** 改成 **文件**，或设置 `WRIGHT_KEY_STORAGE=file`。

环境变量仍然可用，并且优先于这两处。

习惯使用终端的话，也可以把 Key 写入 `~/.wright/.env`，使用各厂商独立的变量名，例如 `DEEPSEEK_API_KEY`。启动时用 `--model 厂商/模型` 选择模型，也可以在会话里用 `/model` 切换，用 `/settings set llm.model 厂商/模型` 设为默认。不要把密钥放进对话、Git 或 `settings.json`。

## 使用 ChatGPT 套餐

运行 `wright --chatgpt-login`，在浏览器完成登录，用 `wright --chatgpt-status` 查看状态，然后选择 OpenAI 模型。已配置的 OpenAI API Key 优先于套餐登录。用 `wright --chatgpt-logout` 退出登录。

## 设置思考强度

很多模型可以调整回答前思考多少。每个模型的档位不同，Wright 只列出当前模型支持的档位，并标出它自己的默认档。强度越高，越适合难题，耗时和 token 用量也越多。只调整当前对话时，在终端输入 `/effort high`，或在 Web 控制台输入框下方的模型菜单里拖动滑块。`default` 表示由厂商决定。选择会随对话保存。新对话的默认值在 **设置 → 模型 → 思考强度** 里修改。

## 连接兼容服务

选择 **添加厂商**，填写服务信息。下图以本地 Ollama 服务为例。

![添加自定义端点，填写本地 Ollama 地址并留空 API Key](../assets/guides/models.zh.png)

连接后，选择模型或手动添加模型 ID。也可以通过文件配置同一端点，把以下条目合并到 `~/.wright/providers.json`。

```json
{"providers":{"ollama":{"name":"Ollama","base_url":"http://localhost:11434/v1","protocol":"chat","key_env":""}}}
```

先单独启动模型服务，再运行 `wright --model ollama/MODEL_ID`，把 `MODEL_ID` 换成已安装且支持工具调用的模型名。多家厂商提供同名模型时，用 `厂商ID/模型ID` 指定来源。连接远程网关时，先核对地址，再提供专用密钥。
