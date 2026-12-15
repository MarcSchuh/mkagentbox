#!/usr/bin/env bash
# CI: install a pinned uv release, checked against the sha256 sum below
# (instead of piping astral.sh/uv/install.sh into sh). x86_64 Linux only
# (the GitHub-hosted runners); locally, install uv the usual way.
#   scripts/install-uv.sh [DIR]          install uv + uvx into DIR (default /usr/local/bin)
# Renovate bumps version and sum together (renovate.json: the sum is the
# digest of the release asset uv-x86_64-unknown-linux-gnu.tar.gz).
set -euo pipefail

# renovate: datasource=github-release-attachments depName=astral-sh/uv
UV_VERSION="0.13.10"
UV_SHA256_X86_64="bf65ac1a0af10f92c522d91ac096c7c0a39657647b155577e7836c2cbbb4526c"

dir="${1:-/usr/local/bin}"
arch="$(uname -m)"
[ "$arch" = x86_64 ] || { echo "unsupported architecture: $arch (x86_64 only)" >&2; exit 1; }
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
tarball="uv-$arch-unknown-linux-gnu.tar.gz"
curl -fsSL -o "$tmp/$tarball" "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/$tarball"
echo "$UV_SHA256_X86_64  $tmp/$tarball" | sha256sum -c --quiet
tar xzf "$tmp/$tarball" -C "$tmp"
install -m 755 "$tmp/uv-$arch-unknown-linux-gnu/uv" "$tmp/uv-$arch-unknown-linux-gnu/uvx" "$dir/"
"$dir/uv" --version
