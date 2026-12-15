#!/usr/bin/env bash
# The "version bump" check for pull requests: a change under src/ or
# packaging/ (what goes into the package) must raise VERSION in
# src/mkagentbox/__init__.py against the base branch, and CHANGELOG.md must
# have a section "## <version> – <date>" for it. Without that, the change
# would be published under a version that already exists (impossible: versions
# are immutable) or never be published at all.
#
#   scripts/check-version-bump.sh <base-commit>
#
# Fix a failing check: scripts/bump-version.sh patch (or minor, major).
set -euo pipefail

here="$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$here"
init=src/mkagentbox/__init__.py

die() { echo "✗ $*" >&2; exit 1; }

base="${1:-}"
[ -n "$base" ] || die "usage: scripts/check-version-bump.sh <base-commit>"
git rev-parse -q --verify "$base^{commit}" >/dev/null || die "unknown base commit: $base"

changed="$(git diff --name-only "$(git merge-base "$base" HEAD)" HEAD -- src packaging)"
if [ -z "$changed" ]; then
  echo "✓ nothing under src/ or packaging/ changed – no version bump needed"
  exit 0
fi

version_of() { sed -n 's/^VERSION = "\(.*\)"$/\1/p'; }
old="$(git show "$base:$init" | version_of)"
new="$(version_of < "$init")"
for v in "$old" "$new"; do
  [[ "$v" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "VERSION is not x.y.z: '$v'"
done
newer() {   # is $1 > $2 (x.y.z)?
  local IFS=. a b i
  read -r -a a <<< "$1"
  read -r -a b <<< "$2"
  for i in 0 1 2; do
    [ "${a[i]}" -gt "${b[i]}" ] && return 0
    [ "${a[i]}" -lt "${b[i]}" ] && return 1
  done
  return 1
}
newer "$new" "$old" || die "src/ or packaging/ changed, but VERSION ($new) is not above the base's ($old).
  Raise it: scripts/bump-version.sh patch (or minor, major)"
grep -q "^## ${new//./\\.} – " CHANGELOG.md || die "CHANGELOG.md has no section '## $new – <date>'.
  scripts/bump-version.sh $new adds it (from '## Unreleased')"
echo "✓ VERSION $old -> $new, CHANGELOG.md has its section"
