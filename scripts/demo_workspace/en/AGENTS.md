# Ledger

A small personal finance web app: Python standard-library backend plus a framework-free frontend.

## Structure

- `ledger/`: backend. `models.py` defines entries, `store.py` reads/writes `data/entries.json`, `summary.py` computes the balance and category totals, and `server.py` serves the JSON API and static page.
- `static/`: frontend (`index.html`, `app.js`, `style.css`).
- `tests/`: unit tests (`python3 -m unittest discover -s tests -v`).

## Commands

```bash
python3 -m unittest discover -s tests -v  # run tests
python3 -m ledger.server                  # start preview at http://127.0.0.1:8000
```

## Conventions

- Always use `decimal.Decimal` for money—never `float`. Format API monetary fields as two-decimal strings such as `"12.30"`.
- Backend must use only the Python standard library; do not add third-party dependencies.
- Frontend uses no framework or build step; keep colors in CSS custom properties at the top of `style.css`.
- Run the test suite after making changes.
