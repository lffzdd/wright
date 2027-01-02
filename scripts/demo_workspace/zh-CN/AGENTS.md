# 小账本

一个记账小网页：Python 标准库写的后端，加一个不依赖框架的前端页面。

## 结构

- `ledger/`：后端。`models.py` 定义账目，`store.py` 读写 `data/entries.json`，`summary.py` 计算余额和分类汇总，`server.py` 提供 JSON API 和静态页面。
- `static/`：前端页面（`index.html`、`app.js`、`style.css`）。
- `tests/`：单元测试（`python3 -m unittest discover -s tests -v`）。

## 常用命令

```bash
python3 -m unittest discover -s tests -v  # 跑测试
python3 -m ledger.server                  # 启动预览，默认 http://127.0.0.1:8000
```

## 约定

- 金额一律用 `decimal.Decimal`，不要用 `float`。API 里的金额用保留两位小数的字符串，比如 `"12.30"`。
- 后端只用 Python 标准库，不要新增第三方依赖。
- 前端不用框架和构建工具；颜色写在 `style.css` 顶部的 CSS 变量里。
- 改完代码要跑测试。
