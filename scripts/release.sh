#!/usr/bin/env bash
# Cuts a release: sets the version, turns "## Unreleased" in CHANGELOG.md into
# the release's section, runs the tests and the package build, commits, tags
# v<version> and pushes main + tag (as the owner, who may push to main).
# The pipeline then publishes the release and the apt repository.
#
#   scripts/release.sh patch|minor|major|<x.y.z> [--no-push]
#
# Needs: a clean checkout of main that is up to date with origin, uv,
# dpkg-deb, and something under "## Unreleased" in CHANGELOG.md.
# --no-push: commit and tag locally only (push later: git push --atomic origin main v<x.y.z>).
set -euo pipefail

here="$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$here"
init=src/mkagentbox/__init__.py

die() { echo "✗ $*" >&2; exit 1; }

bump="" push=1
for arg in "$@"; do
  case "$arg" in
    --no-push) push="" ;;
    -h|--help) awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"; exit 0 ;;
    -*) die "unknown option: $arg" ;;
    *) bump="$arg" ;;
  esac
done
[ -n "$bump" ] || die "usage: scripts/release.sh patch|minor|major|<x.y.z> [--no-push]"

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
tag="v$version"

[ "$(git rev-parse --abbrev-ref HEAD)" = main ] || die "not on main"
[ -z "$(git status --porcelain)" ] || die "the checkout has uncommitted changes"
if [ -n "$push" ]; then
  git fetch --quiet --tags origin main
  [ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || die "main differs from origin/main – pull/push first"
fi
! git rev-parse -q --verify "refs/tags/$tag" >/dev/null || die "tag $tag already exists"

# The Unreleased section must say what changed.
notes="$(awk '/^## Unreleased/ { on = 1; next } /^## / { on = 0 } on && NF' CHANGELOG.md)"
[ -n "$notes" ] || die "CHANGELOG.md: nothing under '## Unreleased' – describe the changes first"

echo "==> Release $current -> $version"
trap 'git checkout --quiet HEAD -- "$init" CHANGELOG.md; echo "✗ release aborted – version and CHANGELOG.md reverted" >&2' ERR
sed -i.bak "s/^VERSION = \".*\"$/VERSION = \"$version\"/" "$init" && rm -f "$init.bak"
awk -v v="$version" -v d="$(date +%Y-%m-%d)" '
  /^## Unreleased/ && !done { print; print ""; print "## " v " – " d; done = 1; next } { print }' \
  CHANGELOG.md > CHANGELOG.md.new && mv CHANGELOG.md.new CHANGELOG.md

echo "==> Tests"
uv run --quiet --frozen pytest -q
echo "==> Package"
SOURCE_DATE_EPOCH="$(date +%s)" scripts/build-deb.sh

git add "$init" CHANGELOG.md
git commit --quiet -m "Release $version"
trap - ERR
git tag -a "$tag" -m "mkagentbox $version"$'\n\n'"$notes"
echo "✓ committed and tagged $tag"
if [ -n "$push" ]; then
  git push --quiet --atomic origin main "$tag"
  echo "✓ pushed – the pipeline publishes $tag: $(git remote get-url origin | sed -E 's#^ssh://git@([^/]+)/#https://\1/#; s#^git@([^:]+):#https://\1/#; s#\.git$##')/actions"
else
  echo "  Push when ready: git push --atomic origin main $tag"
fi
