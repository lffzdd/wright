"""Hosts that package managers download from.

A sandboxed command may reach these without a question, because installing what
a project depends on is part of ordinary work. Listed are hosts that serve
packages or toolchains. Hosts where anyone can keep files of their own, such as
code hosting, object storage and container registries, are not listed, and
neither are hosts that only take uploads. Some registries, npm among them,
publish through the host they serve from; the proxy sees no more than the host,
so it cannot tell the two apart.
"""

from __future__ import annotations

PACKAGE_REGISTRIES = frozenset({
    # Python
    "pypi.org", "files.pythonhosted.org", "bootstrap.pypa.io",
    "conda.anaconda.org", "repo.anaconda.com",
    # JavaScript
    "registry.npmjs.org", "registry.yarnpkg.com", "repo.yarnpkg.com", "jsr.io", "npm.jsr.io", "nodejs.org",
    # Rust
    "crates.io", "index.crates.io", "static.crates.io", "static.rust-lang.org",
    # Go
    "proxy.golang.org", "sum.golang.org",
    # Java and Kotlin
    "repo.maven.apache.org", "repo1.maven.org", "plugins.gradle.org", "plugins-artifacts.gradle.org",
    "services.gradle.org", "maven.google.com",
    # Ruby, PHP, .NET, Elixir, Dart, Haskell, Perl, CocoaPods
    "rubygems.org", "index.rubygems.org", "packagist.org", "repo.packagist.org", "api.nuget.org",
    "hex.pm", "repo.hex.pm", "builds.hex.pm", "pub.dev", "hackage.haskell.org",
    "cpan.metacpan.org", "www.cpan.org", "cdn.cocoapods.org",
    # Mirrors that many people in China have configured
    "pypi.tuna.tsinghua.edu.cn", "mirrors.tuna.tsinghua.edu.cn", "mirrors.ustc.edu.cn", "mirrors.aliyun.com",
    "registry.npmmirror.com", "cdn.npmmirror.com", "goproxy.cn", "rsproxy.cn",
})


def is_package_registry(host: str, port: int) -> bool:
    """Whether ``host`` serves packages; only over HTTPS, so nobody on the way can change them."""
    return port == 443 and host.rstrip(".").lower() in PACKAGE_REGISTRIES
