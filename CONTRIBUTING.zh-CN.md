# 参与 Wright 开发

[English](CONTRIBUTING.md) · [Wright](README.zh-CN.md)

修改前先阅读[项目约定](AGENTS.md)和相关[工程设计](docs/architecture/README.md)。一次聚焦一个问题，修复缺陷时先写能复现问题的测试。

## 验证改动

在仓库根目录使用 [uv](https://docs.astral.sh/uv/) 运行 Python 检查。

```bash
uv sync
uv run pytest -q
uv run ruff check src tests
uv run lint-imports --no-cache
```

浏览器端到端测试（默认不跑）：

```bash
uv sync --group e2e
uv run --group e2e playwright install chromium
WRIGHT_E2E_WEB=1 uv run --group e2e pytest tests/e2e_web
```

Web 控制台源码在 `web/`（`npm ci && npm run build`）。

前端测试和构建产物的要求见 [Web 开发约定](web/AGENTS.md)。提交拉取请求时，请说明改了什么、如何验证、还有哪些场景未覆盖。

## 拉取请求检查

首次运行会执行全部检查。同一 PR 有新推送时，CI 会取消旧运行。`changes` 任务从当前提交的祖先中查找基分支提交相同且检查成功的版本，再比较改动。这样，失败或取消的运行所涉及的改动也会纳入检查。找不到匹配的版本时，CI 会全量运行。

- 只修改贡献指南时，仅运行 `changes`。
- 修改 Web 源码时运行 Web 检查。修改 Web 下的 JSON 或生成的静态资源时，还会运行 Python 测试。
- 修改后端源码时运行 Python 测试、Windows 恢复测试、MXC 兼容性检查和原生隔离测试。
- 修改工作流、仓库根目录的依赖锁文件或其他未分类路径时，运行全部检查。

每次推送到 `main` 都运行全部检查。依赖缓存用于加快安装，选中的任务仍会执行测试。
