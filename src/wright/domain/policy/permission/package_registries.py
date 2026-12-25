"""Hosts that package managers download from.

A sandboxed command may reach these without a question, because installing what
a project depends on is part of ordinary work. Listed are hosts that serve
packages or toolchains, and GitHub: Composer, Swift and Cargo's git dependencies
come from there, as do the programs that many packages fetch while installing.
Google's object storage is listed for Go.
Other code hosts, other object storage and container registries are not listed.

These two and some registries, npm among them, take uploads on the host they serve
from; the proxy sees no more than the host, so it cannot tell the two apart. The
sandbox keeps the user's own accounts away from the command, which leaves a
command that brings an account of its own.
"""

from __future__ import annotations

PACKAGE_REGISTRIES = frozenset({
    # Python
    "pypi.org", "files.pythonhosted.org", "bootstrap.pypa.io",
    "conda.anaconda.org", "repo.anaconda.com",
    # GitHub, without gists
    "github.com", "api.github.com", "codeload.github.com", "raw.githubusercontent.com",
    "objects.githubusercontent.com", "release-assets.githubusercontent.com",
    # JavaScript
    "registry.npmjs.org", "registry.yarnpkg.com", "repo.yarnpkg.com", "jsr.io", "npm.jsr.io", "nodejs.org",
    "deno.land", "dl.deno.land", "bun.sh", "cdn.playwright.dev", "playwright.download.prss.microsoft.com", "binaries.prisma.sh",
    # Rust
    "crates.io", "index.crates.io", "static.crates.io", "static.rust-lang.org",
    # Go
    "proxy.golang.org", "sum.golang.org",
    "storage.googleapis.com",  # where proxy.golang.org sends the download of a large module or a toolchain
    # Java and Kotlin
    "repo.maven.apache.org", "repo1.maven.org", "plugins.gradle.org", "plugins-artifacts.gradle.org",
    "services.gradle.org", "maven.google.com",
    # Ruby, PHP, Swift, .NET, Elixir, Dart, Haskell, Perl, CocoaPods
    "rubygems.org", "index.rubygems.org", "cache.ruby-lang.org",
    "packagist.org", "repo.packagist.org", "getcomposer.org", "phar.phpunit.de", "download.swift.org", "www.swift.org", "api.nuget.org",
    "hex.pm", "repo.hex.pm", "builds.hex.pm", "pub.dev", "hackage.haskell.org",
    "cpan.metacpan.org", "www.cpan.org", "cdn.cocoapods.org",
    # Mirrors that many people in China have configured
    "pypi.tuna.tsinghua.edu.cn", "mirrors.tuna.tsinghua.edu.cn", "mirrors.ustc.edu.cn", "mirrors.aliyun.com",
    "registry.npmmirror.com", "cdn.npmmirror.com", "goproxy.cn", "rsproxy.cn",
})


def is_package_registry(host: str, port: int) -> bool:
    """Whether ``host`` serves packages; only over HTTPS, so nobody on the way can change them."""
    return port == 443 and host.rstrip(".").lower() in PACKAGE_REGISTRIES
