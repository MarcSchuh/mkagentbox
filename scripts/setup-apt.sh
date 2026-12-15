#!/usr/bin/env bash
# Adds the mkagentbox apt repository (GitHub Pages, signed) to Ubuntu
# 24.04 (noble) or 26.04 (resolute) and installs mkagentbox. Run as root
# (or it re-runs itself with sudo):
#
#   sudo scripts/setup-apt.sh
#
# Written files:
#   /etc/apt/keyrings/mkagentbox.asc             the repository's signing key
#   /etc/apt/sources.list.d/mkagentbox.sources   the repository
# Afterwards `sudo apt update && sudo apt upgrade` keeps mkagentbox current
# (and unattended-upgrades does it automatically).
# Options: --no-install (only set up the repository), --dist <codename>.
# Environment: MKAGENTBOX_APT_URL (default https://marcschuh.github.io/mkagentbox).
# Remove: sudo rm the two files above, then sudo apt remove mkagentbox.
set -euo pipefail

base="${MKAGENTBOX_APT_URL:-https://marcschuh.github.io/mkagentbox}"
base="${base%/}"
component=main
supported="noble resolute"

args=("$@")
install=1 dist=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --no-install) install="" ;;
    --dist) dist="${2:?--dist needs a codename}"; shift ;;
    -h|--help) awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

if [ "$(id -u)" != 0 ]; then
  exec sudo --preserve-env=MKAGENTBOX_APT_URL bash "$0" ${args[@]+"${args[@]}"}
fi

if [ -z "$dist" ]; then
  # shellcheck source=/dev/null
  dist="$(. /etc/os-release && echo "${VERSION_CODENAME:-}")"
fi
case " $supported " in
  *" $dist "*) ;;
  *) echo "Error: '$dist' is not supported (packages exist for: $supported)." >&2
     echo "  Pick the closest one with --dist, e.g. --dist noble." >&2
     exit 1 ;;
esac

if ! command -v curl >/dev/null 2>&1; then
  echo "==> Installing curl"
  apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq curl ca-certificates >/dev/null
fi

echo "==> Checking $base"
code="$(curl -sS -o /dev/null -w '%{http_code}' "$base/dists/$dist/InRelease")"
case "$code" in
  200) ;;
  404) echo "Error: no packages for $dist in $base yet." >&2; exit 1 ;;
  *) echo "Error: $base is not reachable (HTTP $code)." >&2; exit 1 ;;
esac

umask 022
install -d -m 755 /etc/apt/keyrings /etc/apt/sources.list.d
curl -fsS "$base/mkagentbox.asc" -o /etc/apt/keyrings/mkagentbox.asc.new
grep -q '^-----BEGIN PGP PUBLIC KEY BLOCK-----' /etc/apt/keyrings/mkagentbox.asc.new \
  || { rm -f /etc/apt/keyrings/mkagentbox.asc.new; echo "Error: $base/mkagentbox.asc is not a public key." >&2; exit 1; }
mv /etc/apt/keyrings/mkagentbox.asc.new /etc/apt/keyrings/mkagentbox.asc
chmod 644 /etc/apt/keyrings/mkagentbox.asc

cat > /etc/apt/sources.list.d/mkagentbox.sources <<EOF
# mkagentbox (scripts/setup-apt.sh)
Types: deb
URIs: $base
Suites: $dist
Components: $component
Architectures: all
Signed-By: /etc/apt/keyrings/mkagentbox.asc
EOF
echo "✓ Repository added: $base $dist $component"

if [ -n "$install" ]; then
  echo "==> Installing mkagentbox"
  apt-get update -qq
  # unattended-upgrades named, not only recommended: apt silently skips a
  # recommended package that needs an upgrade of an installed one (as README.md).
  DEBIAN_FRONTEND=noninteractive apt-get install -y mkagentbox unattended-upgrades
  echo "✓ $(mkagentbox --version 2>/dev/null | sed 's/^/mkagentbox /') installed. Start with: mkagentbox --help"
fi
