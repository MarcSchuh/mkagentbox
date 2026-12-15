#!/usr/bin/env bash
# CI: install a pinned uv release, checked against the sha256 sums below
# (instead of piping astral.sh/uv/install.sh into sh).
#   scripts/install-uv.sh [DIR]          install uv + uvx into DIR (default /usr/local/bin)
#   scripts/install-uv.sh --update-sums  rewrite the sums for UV_VERSION (Renovate runs
#                                        this after bumping UV_VERSION)
set -euo pipefail

# renovate: datasource=pypi depName=uv   (same versions as the GitHub releases)
UV_VERSION="0.13.15"
UV_SHA256_X86_64="0bfe1e1319fcf977189b2cae1e39de6525f9412714a580b5c6d209d03e7dceab"
UV_SHA256_AARCH64="9c7ffc5ef480251577f6388ef1c09b5d717a61df5b23bdbd03ebf63ee9102767"

base="https://github.com/astral-sh/uv/releases/download/$UV_VERSION"

if [ "${1:-}" = "--update-sums" ]; then
  self="${BASH_SOURCE[0]}"
  for arch in x86_64 aarch64; do
    sum="$(curl -fsSL "$base/uv-$arch-unknown-linux-gnu.tar.gz.sha256" | cut -d' ' -f1)"
    [[ "$sum" =~ ^[0-9a-f]{64}$ ]] || { echo "no sha256 for $arch" >&2; exit 1; }
    var="UV_SHA256_$(echo "$arch" | tr '[:lower:]' '[:upper:]')"
    sed -i.bak "s/^$var=\".*\"$/$var=\"$sum\"/" "$self" && rm -f "$self.bak"
  done
  exit 0
fi

dir="${1:-/usr/local/bin}"
arch="$(uname -m)"
case "$arch" in
  x86_64) sum="$UV_SHA256_X86_64" ;;
  aarch64|arm64) arch=aarch64; sum="$UV_SHA256_AARCH64" ;;
  *) echo "unsupported architecture: $arch" >&2; exit 1 ;;
esac
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
tarball="uv-$arch-unknown-linux-gnu.tar.gz"
curl -fsSL -o "$tmp/$tarball" "$base/$tarball"
echo "$sum  $tmp/$tarball" | sha256sum -c --quiet
tar xzf "$tmp/$tarball" -C "$tmp"
install -m 755 "$tmp/uv-$arch-unknown-linux-gnu/uv" "$tmp/uv-$arch-unknown-linux-gnu/uvx" "$dir/"
"$dir/uv" --version
