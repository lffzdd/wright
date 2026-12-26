"""``file://`` addresses, which editors, browsers and models use for paths."""

from __future__ import annotations

import os
from urllib.parse import unquote
from urllib.request import url2pathname


def path_of(url_path: str) -> str:
    """The path that the path part of a ``file://`` address means here: ``/C:/a%20b`` is ``C:\\a b`` on Windows."""
    return url2pathname(unquote(url_path) if os.name == "nt" else url_path)


__all__ = ["path_of"]
