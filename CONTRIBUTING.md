# Contributing to Wright

[简体中文](CONTRIBUTING.zh-CN.md) · [Wright](README.md)

Read the [project conventions](AGENTS.md) and the relevant [architecture notes](docs/architecture/README.md) before editing. Keep changes focused. For a bug fix, reproduce the failure in a test first.

## Check your changes

From the repository root, run the Python checks with [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest -q
uv run ruff check src tests
uv run lint-imports --no-cache
```

Browser end-to-end tests (opt-in):

```bash
uv sync --group e2e
uv run --group e2e playwright install chromium
WRIGHT_E2E_WEB=1 uv run --group e2e pytest tests/e2e_web
```

The Web console source is in `web/` (`npm ci && npm run build`).

Follow the [Web development guide](web/AGENTS.md) for front-end tests and generated assets. In your pull request, describe the change, how you verified it and any remaining gaps.
