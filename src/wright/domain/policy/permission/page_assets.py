"""Hosts that web pages commonly load fonts, libraries and sample pictures from.

A page the agent is building may load these while the agent looks at it. Without
them it would judge a page without its fonts and pictures, and the user would
see another one. Listed are hosts that serve the same public files to everyone;
hosts that collect data, such as analytics, or that let anybody read what a
request brought are not. This opens nothing to commands and no website to visit.
"""

from __future__ import annotations

PAGE_ASSETS = frozenset({
    # Fonts and icons
    "fonts.googleapis.com", "fonts.gstatic.com", "fonts.bunny.net", "use.fontawesome.com", "rsms.me",
    # Libraries
    "cdn.jsdelivr.net", "fastly.jsdelivr.net", "unpkg.com", "cdnjs.cloudflare.com", "esm.sh", "cdn.skypack.dev",
    "ajax.googleapis.com", "code.jquery.com", "cdn.tailwindcss.com", "d3js.org", "cdn.plot.ly",
    # Sample pictures and map tiles
    "images.unsplash.com", "plus.unsplash.com", "images.pexels.com", "picsum.photos", "fastly.picsum.photos",
    "placehold.co", "upload.wikimedia.org", "tile.openstreetmap.org",
})


def is_page_asset_host(host: str, port: int) -> bool:
    """Whether pages may load from ``host``; only over HTTPS, so nobody on the way can change the files."""
    return port == 443 and host.rstrip(".").lower() in PAGE_ASSETS


__all__ = ["PAGE_ASSETS", "is_page_asset_host"]
