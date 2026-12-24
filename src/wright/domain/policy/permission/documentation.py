"""Sites with the official documentation of languages, tools and services.

``web_fetch`` may read these without a question: looking something up is part
of ordinary work, and nobody but the publisher sees which address was asked
for. Hosts where anyone can publish pages of their own are not listed, such as
code hosting, wikis and documentation built from every package that is uploaded.
"""

from __future__ import annotations

from urllib.parse import urlsplit

DOCUMENTATION_HOSTS = frozenset({
    # Python
    "docs.python.org", "peps.python.org", "packaging.python.org", "pip.pypa.io", "docs.astral.sh", "docs.pytest.org",
    "docs.djangoproject.com", "flask.palletsprojects.com", "fastapi.tiangolo.com", "docs.sqlalchemy.org",
    "numpy.org", "pandas.pydata.org", "matplotlib.org", "scikit-learn.org", "docs.pytorch.org",
    # Web and JavaScript
    "developer.mozilla.org", "www.w3.org", "nodejs.org", "docs.npmjs.com", "www.typescriptlang.org", "react.dev",
    "zh-hans.react.dev", "vuejs.org", "cn.vuejs.org", "vite.dev", "cn.vite.dev", "nextjs.org", "svelte.dev",
    "angular.dev", "tailwindcss.com", "eslint.org", "playwright.dev", "bun.sh", "docs.deno.com",
    # Other languages
    "doc.rust-lang.org", "go.dev", "docs.oracle.com", "docs.spring.io", "kotlinlang.org", "docs.swift.org",
    "developer.apple.com", "developer.android.com", "learn.microsoft.com", "docs.ruby-lang.org",
    "guides.rubyonrails.org", "www.php.net", "laravel.com",
    # Databases, tools and services
    "www.postgresql.org", "dev.mysql.com", "www.sqlite.org", "redis.io", "www.mongodb.com", "git-scm.com",
    "www.gnu.org", "man7.org", "nginx.org", "docs.docker.com", "kubernetes.io", "developer.hashicorp.com",
    "docs.aws.amazon.com", "docs.cloud.google.com", "docs.github.com", "docs.gitlab.com",
    # Standards
    "www.rfc-editor.org", "datatracker.ietf.org",
    # Models and agents
    "platform.openai.com", "developers.openai.com", "platform.claude.com", "docs.claude.com", "code.claude.com",
    "ai.google.dev", "modelcontextprotocol.io", "agentclientprotocol.com",
})


def is_documentation(url: str) -> bool:
    """Whether ``url`` is a page of a listed site; only over HTTPS, so nobody on the way can change it."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return (parts.scheme.lower() == "https" and port in {None, 443} and parts.username is None
            and (parts.hostname or "").rstrip(".").lower() in DOCUMENTATION_HOSTS)
