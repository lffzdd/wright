"""A push or pull request on an approval, in the interface language."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..i18n import t


def publication_lines(publication: Mapping[str, Any]) -> str:
    def field(name: str, value: object) -> str:
        return f"{t(f'permission.publication.{name}')}: {value}"

    branch = str(publication["branch"])
    if publication.get("new_branch"):
        branch += f" ({t('permission.publication.new_branch')})"
    lines = [field("remote", f"{publication['remote']} → {publication['url']}")]
    if publication.get("configured_url"):
        lines.append(t("permission.publication.rewritten", url=publication["configured_url"]))
    lines += [field("branch", branch), field("commit", publication["commit"]), field("commits", publication["commit_count"])]
    commits = publication.get("commits") or ()
    lines += [f"  {item['sha'][:10]} {item['subject']}" for item in commits]
    if hidden := int(publication["commit_count"]) - len(commits):
        lines.append("  " + t("permission.publication.more", count=hidden))
    if publication["kind"] == "pull_request":
        lines += [
            field("repository", publication["repository"]),
            field("base", publication["base"]),
            field("head", publication["head"]),
            field("title", publication["title"]),
        ]
        if publication.get("draft"):
            lines.append(t("permission.publication.draft"))
        lines += [f"{t('permission.publication.body')}:", str(publication["body"]) or t("permission.publication.no_body")]
    return "\n".join(lines)


__all__ = ["publication_lines"]
