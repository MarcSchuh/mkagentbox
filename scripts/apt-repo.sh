#!/usr/bin/env bash
# Builds the signed apt repository that GitHub Pages serves
# (https://marcschuh.github.io/mkagentbox): one pool, a suite per supported
# release (Ubuntu: noble, resolute; Debian: bookworm, trixie), component main,
# architecture all.
#
#   scripts/apt-repo.sh [--no-download] <out dir> [file.deb...]
#
# The packages are the .debs of all published GitHub releases (the releases
# are the source of truth; each file is checked against its release's
# SHA256SUMS), plus the files given. --no-download: only the files given.
# Pages keeps only the last deployment, so every build contains every version.
#
# Signing key: APT_SIGNING_KEY (ASCII-armored secret key without passphrase)
# is imported into a temporary keyring; without it, the default keyring's key
# APT_SIGNING_KEY_ID is used. out/mkagentbox.asc is its public key.
# Environment: REPOSITORY (owner/name), GITHUB_TOKEN (optional, API rate limit),
# DISTRIBUTIONS. Needs: curl, gpg, apt-ftparchive (apt-utils), python3 or uv.
set -euo pipefail
umask 022

repo="${REPOSITORY:-MarcSchuh/mkagentbox}"
api="${GITHUB_API_URL:-https://api.github.com}/repos/$repo"
dists="${DISTRIBUTIONS:-noble resolute bookworm trixie}"     # Ubuntu 24.04/26.04, Debian 12/13
component=main
origin=mkagentbox

download=1
if [ "${1:-}" = "--no-download" ]; then download=""; shift; fi
[ "$#" -ge 1 ] || { echo "Usage: $0 [--no-download] <out dir> [file.deb...]" >&2; exit 2; }
out="$1"; shift
for cmd in curl gpg apt-ftparchive; do
  command -v "$cmd" >/dev/null 2>&1 || { echo "Error: $cmd is missing." >&2; exit 1; }
done
if command -v python3 >/dev/null 2>&1; then py() { python3 -c "$@"; }
else py() { uv run --quiet --no-project python -c "$@"; }; fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
pool="$out/pool/$component/m/mkagentbox"
rm -rf "$out"
mkdir -p "$pool"

if [ -n "${APT_SIGNING_KEY:-}" ]; then
  export GNUPGHOME="$tmp/gnupg"
  install -d -m 700 "$GNUPGHOME"
  printf '%s\n' "$APT_SIGNING_KEY" | gpg --batch --quiet --import
fi
key="${APT_SIGNING_KEY_ID:-$(gpg --batch --with-colons --list-secret-keys | awk -F: '$1 == "fpr" { print $10; exit }')}"
[ -n "$key" ] || { echo "Error: no signing key (APT_SIGNING_KEY or APT_SIGNING_KEY_ID)." >&2; exit 1; }
gpg --batch --armor --export "$key" > "$out/mkagentbox.asc"
[ -s "$out/mkagentbox.asc" ] || { echo "Error: signing key $key not found." >&2; exit 1; }
echo "==> Signing key: $(gpg --batch --with-colons --fingerprint "$key" | awk -F: '$1 == "fpr" { print $10; exit }')"

if [ -n "$download" ]; then
  # The token goes to curl via a config file, not on the command line.
  : > "$tmp/auth"
  [ -z "${GITHUB_TOKEN:-}" ] || printf 'header = "Authorization: Bearer %s"\n' "$GITHUB_TOKEN" > "$tmp/auth"
  curl -fsS --retry 3 -K "$tmp/auth" -H 'Accept: application/vnd.github+json' \
    "$api/releases?per_page=100" > "$tmp/releases.json"
  # Published releases only (no drafts); per release: tag, .deb URL, SHA256SUMS URL.
  py 'import json, sys
for r in json.load(open(sys.argv[1])):
    if r["draft"]:
        continue
    urls = {a["name"]: a["browser_download_url"] for a in r["assets"]}
    debs = [n for n in urls if n.startswith("mkagentbox_") and n.endswith("_all.deb")]
    if len(debs) == 1 and "SHA256SUMS" in urls:
        print(r["tag_name"], debs[0], urls[debs[0]], urls["SHA256SUMS"])
    else:
        print("skipped release without .deb and SHA256SUMS:", r["tag_name"], file=sys.stderr)' \
    "$tmp/releases.json" > "$tmp/list"
  while read -r tag name url sums; do
    curl -fsSL --retry 3 -o "$tmp/$name" "$url"
    curl -fsSL --retry 3 -o "$tmp/SHA256SUMS" "$sums"
    (cd "$tmp" && grep -E "  $name\$" SHA256SUMS | sha256sum -c --quiet) \
      || { echo "Error: $name ($tag) does not match its release's SHA256SUMS." >&2; exit 1; }
    mv "$tmp/$name" "$pool/$name"
    echo "✓ $tag: $name"
  done < "$tmp/list"
fi
for deb in "$@"; do
  name="$(basename -- "$deb")"
  if [ -e "$pool/$name" ] && ! cmp -s "$deb" "$pool/$name"; then
    echo "Error: $name is already published with other content – versions are immutable." >&2
    exit 1
  fi
  cp "$deb" "$pool/$name"
  echo "✓ local: $name"
done
compgen -G "$pool/*.deb" >/dev/null || { echo "Error: no packages." >&2; exit 1; }

# SHA256 only (apt ignores MD5 and SHA1 anyway).
hashes=(-o APT::FTPArchive::MD5=false -o APT::FTPArchive::SHA1=false -o APT::FTPArchive::SHA512=false)
for dist in $dists; do
  case "$dist" in
    noble|resolute) os=Ubuntu ;;
    bookworm|trixie) os=Debian ;;
    *) os=Linux ;;
  esac
  d="$out/dists/$dist"
  mkdir -p "$d/$component/binary-all"
  (cd "$out" && apt-ftparchive "${hashes[@]}" packages "pool/$component") > "$d/$component/binary-all/Packages"
  gzip -9nk "$d/$component/binary-all/Packages"
  apt-ftparchive "${hashes[@]}" \
    -o APT::FTPArchive::Release::Origin="$origin" -o APT::FTPArchive::Release::Label="$origin" \
    -o APT::FTPArchive::Release::Suite="$dist" -o APT::FTPArchive::Release::Codename="$dist" \
    -o APT::FTPArchive::Release::Architectures=all -o APT::FTPArchive::Release::Components="$component" \
    -o APT::FTPArchive::Release::Description="mkagentbox for $os $dist" \
    release "$d" > "$tmp/Release"
  mv "$tmp/Release" "$d/Release"
  gpg --batch --yes --local-user "$key" --digest-algo SHA512 --clearsign -o "$d/InRelease" "$d/Release"
  gpg --batch --yes --local-user "$key" --digest-algo SHA512 --armor --detach-sign -o "$d/Release.gpg" "$d/Release"
  echo "✓ $dist: $(grep -c '^Package: ' "$d/$component/binary-all/Packages") package version(s)"
done
cat > "$out/index.html" <<'HTML'
<!doctype html>
<meta charset="utf-8">
<title>mkagentbox apt repository</title>
<p>apt repository of <a href="https://github.com/MarcSchuh/mkagentbox">mkagentbox</a>.
Installation: see the <a href="https://github.com/MarcSchuh/mkagentbox#install">README</a>.
Signing key: <a href="mkagentbox.asc">mkagentbox.asc</a>.</p>
HTML
echo "✓ $out"
