#!/usr/bin/env bash
# CI: install a pinned gitleaks release (secret scan), checked against the
# sha256 sums below.
#   scripts/install-gitleaks.sh [DIR]          install gitleaks into DIR (default /usr/local/bin)
#   scripts/install-gitleaks.sh --update-sums  rewrite the sums for GITLEAKS_VERSION (Renovate
#                                              runs this after bumping GITLEAKS_VERSION)
set -euo pipefail

# renovate: datasource=github-releases depName=gitleaks/gitleaks extractVersion=^v(?<version>.+)$
GITLEAKS_VERSION="8.30.1"
GITLEAKS_SHA256_X64="551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"
GITLEAKS_SHA256_ARM64="e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080"

base="https://github.com/gitleaks/gitleaks/releases/download/v$GITLEAKS_VERSION"

if [ "${1:-}" = "--update-sums" ]; then
  self="${BASH_SOURCE[0]}"
  sums="$(curl -fsSL "$base/gitleaks_${GITLEAKS_VERSION}_checksums.txt")"
  for arch in x64 arm64; do
    sum="$(awk -v f="gitleaks_${GITLEAKS_VERSION}_linux_$arch.tar.gz" '$2 == f { print $1 }' <<<"$sums")"
    [[ "$sum" =~ ^[0-9a-f]{64}$ ]] || { echo "no sha256 for $arch" >&2; exit 1; }
    var="GITLEAKS_SHA256_$(echo "$arch" | tr '[:lower:]' '[:upper:]')"
    sed -i.bak "s/^$var=\".*\"$/$var=\"$sum\"/" "$self" && rm -f "$self.bak"
  done
  exit 0
fi

dir="${1:-/usr/local/bin}"
case "$(uname -m)" in
  x86_64) arch=x64; sum="$GITLEAKS_SHA256_X64" ;;
  aarch64|arm64) arch=arm64; sum="$GITLEAKS_SHA256_ARM64" ;;
  *) echo "unsupported architecture: $(uname -m)" >&2; exit 1 ;;
esac
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
tarball="gitleaks_${GITLEAKS_VERSION}_linux_$arch.tar.gz"
curl -fsSL -o "$tmp/$tarball" "$base/$tarball"
echo "$sum  $tmp/$tarball" | sha256sum -c --quiet
tar xzf "$tmp/$tarball" -C "$tmp" gitleaks
install -m 755 "$tmp/gitleaks" "$dir/"
"$dir/gitleaks" version
