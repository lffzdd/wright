# 更新和导入

## 更新

- `application/settings/releases.py` 从 GitHub 找正式版本，`updates.py` 决定装什么，`infrastructure/runtime/installation.py` 用当初安装 Wright 的工具（uv tool、pipx 或 pip）执行。
- 安装包来自 Release 附带的 wheel，地址里带 `sha256`，安装工具会核对。
- 装完先运行一次 `wright --version`。启动不了就装回原来的来源，原来的来源读自 `direct_url.json`。
- 桌面 app 里的 Wright 不替换自己，由 app 整体更新，见 [桌面 app](desktop.md#更新)。
- 每 20 小时最多问一次 GitHub，在后台线程里问，结果记在 `~/.wright/updates.json`。界面只读这个文件，启动不等网络。不会自动安装。
- 推送 `v*` 标签会触发 `.github/workflows/release.yml`。标签必须与 `src/wright/__init__.py` 的版本一致，`CHANGELOG.md` 必须有这一版的内容。

## 导入

- `infrastructure/migration/` 里每个工具一个读取器，只读文件，返回 `domain/model/migration.py` 里的通用结构。新增一个工具只需要再写一个读取器。
- `application/migration/service.py` 做预览和写入。已有的同名内容一律保留；读到但不导入的内容带原因代码，界面负责解释。
- 权限规则只在意思不变时导入。`allow` 不能准确表达就不导入；`deny` 和 `ask` 不能表达时会列出来，不会静默丢掉。绕过审批的模式从不导入。
- 会话转成 Wright 自己的记录，不保留原格式：工具名换成对应的内置工具，调用编号重新生成，较早的工具输出截短，末尾加一条 `session_imported` 消息，告诉模型以上发生在别的工具里。导入的读取记录不算“已读过文件”，编辑前仍要重新读。
- `~/.wright/imports.json` 记录每个来源文件对应的会话。来源更新后，只有在 Wright 里没动过的会话才会被替换。
