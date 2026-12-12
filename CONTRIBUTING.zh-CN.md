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
