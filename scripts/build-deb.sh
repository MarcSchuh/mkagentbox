#!/usr/bin/env bash
# Builds dist/mkagentbox_<version>_all.deb: the zipapp (scripts/build-pyz.sh)
# as /usr/bin/mkagentbox plus docs, the unattended-upgrades rule
# /etc/apt/apt.conf.d/51mkagentbox and the apt pinning
# /etc/apt/preferences.d/mkagentbox (both conffiles; a lintian override says
# why the pinning is there). Architecture all, needs python3 >= 3.11
# (Ubuntu 24.04+, Debian 12+). Build host needs uv, dpkg-deb, gzip.
set -euo pipefail
umask 022

here="$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
version="$(sed -n 's/^VERSION = "\(.*\)"$/\1/p' "$here/src/mkagentbox/__init__.py")"
[ -n "$version" ] || { echo "Error: VERSION not found in src/mkagentbox/__init__.py" >&2; exit 1; }
out="$here/dist/mkagentbox_${version}_all.deb"
root="$(mktemp -d)"
trap 'rm -rf "$root"' EXIT
# Reproducible: timestamps from the last commit (or a fixed date outside git).
export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(git -C "$here" log -1 --format=%ct 2>/dev/null || echo 1577836800)}"

install -d "$root/DEBIAN" "$root/usr/bin" "$root/usr/share/doc/mkagentbox" "$root/etc/apt/apt.conf.d" \
  "$root/etc/apt/preferences.d" "$root/usr/share/lintian/overrides"
OUT="$root/usr/bin/mkagentbox" INTERPRETER=/usr/bin/python3 "$here/scripts/build-pyz.sh" >/dev/null
install -m 644 "$here/packaging/51mkagentbox" "$root/etc/apt/apt.conf.d/51mkagentbox"
install -m 644 "$here/packaging/preferences" "$root/etc/apt/preferences.d/mkagentbox"
printf '%s\n' /etc/apt/apt.conf.d/51mkagentbox /etc/apt/preferences.d/mkagentbox > "$root/DEBIAN/conffiles"
install -m 644 "$here/packaging/lintian-overrides" "$root/usr/share/lintian/overrides/mkagentbox"
install -m 644 "$here/packaging/copyright" "$root/usr/share/doc/mkagentbox/copyright"
for doc in README.md USAGE.md SECURITY.md; do
  install -m 644 "$here/$doc" "$root/usr/share/doc/mkagentbox/$doc"
  gzip -9n "$root/usr/share/doc/mkagentbox/$doc"
done
cat > "$root/usr/share/doc/mkagentbox/changelog" <<CHANGELOG
mkagentbox ($version) unstable; urgency=medium

  * Release $version. Changes: https://github.com/MarcSchuh/mkagentbox/blob/v$version/CHANGELOG.md

 -- $(sed -n 's/^Maintainer: //p' "$here/packaging/control")  $(date -u -R -d "@$SOURCE_DATE_EPOCH")
CHANGELOG
gzip -9n "$root/usr/share/doc/mkagentbox/changelog"

size="$(du -sk --exclude=DEBIAN "$root" | cut -f1)"
sed -e "s/@VERSION@/$version/" -e "s/@SIZE@/$size/" "$here/packaging/control" > "$root/DEBIAN/control"
find "$root" -type d -exec chmod 755 {} +
find "$root" -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} +

mkdir -p "$here/dist"
dpkg-deb --root-owner-group -Zxz --build "$root" "$out" >/dev/null
echo "✓ $out"
