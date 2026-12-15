#!/usr/bin/env bash
# Raises VERSION in src/mkagentbox/__init__.py and turns "## Unreleased" in
# CHANGELOG.md into the new version's section (dated today), like
# scripts/release.sh but without tests, commit or tag. For pull requests that
# must carry their own version (the "version bump" check).
#
#   scripts/bump-version.sh patch|minor|major|<x.y.z> [--images]
#
# --images: add a bullet naming the container images changed in the working
# tree (against HEAD) under src/mkagentbox/templates/. Renovate runs
# "bash scripts/bump-version.sh patch --images" on its "container images"
# pull requests (renovate.json, postUpgradeTasks). Renovate starts every
# branch update from the base branch, so the bump is always base + 1.
set -euo pipefail

here="$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$here"
init=src/mkagentbox/__init__.py

die() { echo "✗ $*" >&2; exit 1; }

bump="" images=""
for arg in "$@"; do
  case "$arg" in
    --images) images=1 ;;
    -h|--help) awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"; exit 0 ;;
    -*) die "unknown option: $arg" ;;
    *) bump="$arg" ;;
  esac
done
[ -n "$bump" ] || die "usage: scripts/bump-version.sh patch|minor|major|<x.y.z> [--images]"

current="$(sed -n 's/^VERSION = "\(.*\)"$/\1/p' "$init")"
[[ "$current" =~ ^([0-9]+)\.([0-9]+)\.([0-9]+)$ ]] || die "VERSION in $init is not x.y.z: $current"
major="${BASH_REMATCH[1]}" minor="${BASH_REMATCH[2]}" patch="${BASH_REMATCH[3]}"
case "$bump" in
  major) version="$((major + 1)).0.0" ;;
  minor) version="$major.$((minor + 1)).0" ;;
  patch) version="$major.$minor.$((patch + 1))" ;;
  *) [[ "$bump" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "not a version: $bump (x.y.z, patch, minor or major)"
     version="$bump" ;;
esac

note=""
if [ -n "$images" ]; then
  # The image references on added lines: FROM, COPY --from=, ARG BASE_IMAGE=.
  refs="$(git diff -U0 HEAD -- src/mkagentbox/templates \
    | sed -n -E 's/^\+(FROM |COPY --from=|ARG BASE_IMAGE=)([^ ]+).*/\2/p' | sed -E 's/@sha256:([0-9a-f]{12})[0-9a-f]*/@sha256:\1…/' \
    | sort -u | awk 'NR > 1 { printf ", " } { printf "`%s`", $0 }')"
  [ -n "$refs" ] || die "--images: no changed image reference under src/mkagentbox/templates"
  note="- Container images updated (Renovate): $refs. Setups build their image anew on the next start."
fi

sed -i.bak "s/^VERSION = \".*\"$/VERSION = \"$version\"/" "$init" && rm -f "$init.bak"
# The section's bullets keep their order, the note comes last; blank lines
# inside the section are dropped (one bullet per line).
awk -v v="$version" -v d="$(date -u +%Y-%m-%d)" -v note="$note" '
  /^## Unreleased/ && !done { print; print ""; print "## " v " – " d; print ""; done = 1; open = 1; next }
  open && /^[[:space:]]*$/ { next }
  open && /^## / { if (note != "") print note; print ""; open = 0 }
  { print }
  END { if (open && note != "") print note }' CHANGELOG.md > CHANGELOG.md.new
grep -q "^## $version – " CHANGELOG.md.new || { rm -f CHANGELOG.md.new; die "CHANGELOG.md has no '## Unreleased'"; }
mv CHANGELOG.md.new CHANGELOG.md
echo "VERSION $current -> $version"
