#!/usr/bin/env bash
# Creates the GitHub release of a tag with the given files attached:
# a draft first, the files, then it is published. With immutable releases
# (repository setting) a published release cannot change anymore.
#
#   scripts/github-release.sh <tag> <file>...
#
# A published release of the tag is left alone (re-running a pipeline):
# versions are immutable, a fix needs a new version. A leftover draft of the
# tag (an aborted run) is replaced. Release text: the tag's section of CHANGELOG.md.
# Environment: GITHUB_TOKEN (contents: write), REPOSITORY (owner/name).
set -euo pipefail
umask 077

here="$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
repo="${REPOSITORY:-MarcSchuh/mkagentbox}"
api="${GITHUB_API_URL:-https://api.github.com}/repos/$repo"
uploads="https://uploads.github.com/repos/$repo"
[ "$#" -ge 2 ] || { echo "Usage: $0 <tag> <file>..." >&2; exit 2; }
[ -n "${GITHUB_TOKEN:-}" ] || { echo "Error: GITHUB_TOKEN is not set." >&2; exit 1; }
tag="$1"; shift

# The token goes to curl via a config file, not on the command line.
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
printf 'header = "Authorization: Bearer %s"\nheader = "Accept: application/vnd.github+json"\n' \
  "$GITHUB_TOKEN" > "$tmp/auth"
call() { curl -fsS --retry 3 -K "$tmp/auth" "$@"; }
if command -v python3 >/dev/null 2>&1; then py() { python3 -c "$@"; }
else py() { uv run --quiet --no-project python -c "$@"; }; fi

version="${tag#v}"
notes="$(awk -v v="## $version " 'index($0, v) == 1 { f = 1; next } f && /^## / { exit } f' "$here/CHANGELOG.md")"

# Drafts are not found by tag (releases/tags/<tag>): list them.
call "$api/releases?per_page=100" > "$tmp/releases.json"
existing="$(py 'import json, sys
for r in json.load(open(sys.argv[1])):
    if r["tag_name"] == sys.argv[2]:
        print(r["id"], "draft" if r["draft"] else "published")' "$tmp/releases.json" "$tag")"
while read -r id state; do
  [ -n "$id" ] || continue
  if [ "$state" = published ]; then
    echo "✓ Release $tag is already published – kept as it is (the apt repository is built from it)"
    exit 0
  fi
  call -o /dev/null -X DELETE "$api/releases/$id"
  echo "==> Removed a leftover draft of $tag"
done <<< "$existing"

py 'import json, sys
print(json.dumps({"tag_name": sys.argv[1], "name": "mkagentbox " + sys.argv[2], "body": sys.argv[3].strip(),
                  "draft": True}))' "$tag" "$version" "$notes" > "$tmp/release.json"
id="$(call -X POST --data-binary "@$tmp/release.json" "$api/releases" \
      | py 'import json, sys; print(json.load(sys.stdin)["id"])')"
echo "==> Draft release $tag created"

for file in "$@"; do
  name="$(basename -- "$file")"
  call -o /dev/null -X POST -H 'Content-Type: application/octet-stream' --data-binary "@$file" \
    "$uploads/releases/$id/assets?name=$name"
  echo "✓ attached $name"
done

call -o /dev/null -X PATCH --data-binary '{"draft": false, "make_latest": "true"}' "$api/releases/$id"
echo "✓ published: https://github.com/$repo/releases/tag/$tag"
