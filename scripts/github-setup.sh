#!/usr/bin/env bash
# One-time setup of the GitHub repository, run by its OWNER on their own
# computer (needs admin rights; a collaborator's token cannot do this):
#
#   scripts/github-setup.sh [--repo owner/name] [--rotate-key]
#
# Needs: gh (logged in as the owner: gh auth login), gpg, curl.
# Safe to run again: every step checks or overwrites its own settings only.
#
#  1. Actions: only actions owned by GitHub, pinned to a full commit SHA;
#     read-only GITHUB_TOKEN by default, it may not approve pull requests;
#     workflows of outside contributors wait for approval.
#  2. GitHub Pages, built by GitHub Actions (the apt repository).
#  3. Environments "release" (the signing key) and "github-pages": only tags
#     v* may deploy to them.
#  4. The apt signing key: a new ed25519 key, stored as secret APT_SIGNING_KEY
#     of "release" (skipped if the secret exists; --rotate-key replaces it).
#     The private key is not kept on this computer except in an encrypted
#     backup file in your home directory (you choose its passphrase).
#  5. Rulesets: main (pull request + required checks, no force-push, no
#     deletion; repository admins may bypass) and tags v* (no update, no deletion).
#  6. Immutable releases, private vulnerability reporting, secret scanning.
#  Renovate (GitHub App) has to be installed in the browser; the script
#  prints how.
set -euo pipefail
umask 077

repo="MarcSchuh/mkagentbox"
rotate=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --repo) repo="${2:?--repo needs owner/name}"; shift ;;
    --rotate-key) rotate=1 ;;
    -h|--help) awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

die() { echo "✗ $*" >&2; exit 1; }
ok() { echo "✓ $*"; }
step() { echo; echo "==> $*"; }
# gh api with a JSON body from stdin.
put() { gh api --silent -X "$1" "$2" --input -; }

for cmd in gh gpg curl; do
  command -v "$cmd" >/dev/null 2>&1 || die "$cmd is missing (Ubuntu: sudo apt install gh gnupg curl)."
done
gh auth status >/dev/null 2>&1 || die "gh is not logged in: gh auth login"
me="$(gh api user --jq .login)"
admin="$(gh api "repos/$repo" --jq .permissions.admin)"
[ "$admin" = true ] || die "$me has no admin rights on $repo. Log in as the owner: gh auth login"
ok "logged in as $me, admin of $repo"

step "1. Actions settings"
put PUT "repos/$repo/actions/permissions" <<'JSON'
{"enabled": true, "allowed_actions": "selected", "sha_pinning_required": true}
JSON
put PUT "repos/$repo/actions/permissions/selected-actions" <<'JSON'
{"github_owned_allowed": true, "verified_allowed": false, "patterns_allowed": []}
JSON
put PUT "repos/$repo/actions/permissions/workflow" <<'JSON'
{"default_workflow_permissions": "read", "can_approve_pull_request_reviews": false}
JSON
ok "only GitHub's own actions, pinned by SHA; read-only token; it cannot approve pull requests"
if put PUT "repos/$repo/actions/permissions/fork-pr-contributor-approval" <<'JSON' 2>/dev/null
{"approval_policy": "all_external_contributors"}
JSON
then ok "workflows from outside contributors wait for approval"
else echo "  ! could not set it here: Settings → Actions → General → 'Require approval for all external contributors'"
fi

step "2. GitHub Pages (source: GitHub Actions)"
if gh api "repos/$repo/pages" >/dev/null 2>&1; then
  put PUT "repos/$repo/pages" <<'JSON'
{"build_type": "workflow", "https_enforced": true}
JSON
else
  put POST "repos/$repo/pages" <<'JSON'
{"build_type": "workflow"}
JSON
fi
ok "Pages: $(gh api "repos/$repo/pages" --jq .html_url)"

step "3. Environments: only tags v* may deploy"
for env in release github-pages; do
  put PUT "repos/$repo/environments/$env" <<'JSON'
{"deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}
JSON
  policies="$(gh api "repos/$repo/environments/$env/deployment-branch-policies" \
              --jq '.branch_policies[] | "\(.id) \(.type) \(.name)"')"
  while read -r id type name; do
    [ -n "$id" ] || continue
    [ "$type $name" = "tag v*" ] && continue
    gh api --silent -X DELETE "repos/$repo/environments/$env/deployment-branch-policies/$id"
  done <<< "$policies"
  if ! grep -qx '[0-9]* tag v\*' <<< "$policies"; then
    put POST "repos/$repo/environments/$env/deployment-branch-policies" <<'JSON'
{"name": "v*", "type": "tag"}
JSON
  fi
  ok "$env: tags v* only"
done

step "4. apt signing key (secret APT_SIGNING_KEY of the environment release)"
if gh api "repos/$repo/environments/release/secrets" --jq '.secrets[].name' | grep -qx APT_SIGNING_KEY && [ -z "$rotate" ]; then
  ok "the secret exists – kept (a new key: --rotate-key; every user then has to fetch the new public key)"
else
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' EXIT
  export GNUPGHOME="$tmp/gnupg"
  install -d -m 700 "$GNUPGHOME"
  uid="mkagentbox apt repository (https://github.com/$repo)"
  gpg --batch --quiet --passphrase '' --quick-gen-key "$uid" ed25519 sign never
  fpr="$(gpg --batch --with-colons --list-secret-keys | awk -F: '$1 == "fpr" { print $10; exit }')"
  gpg --batch --armor --export-secret-keys "$fpr" > "$tmp/secret.asc"
  keyfile="$HOME/mkagentbox-apt-key-$(date +%Y%m%d-%H%M%S)"
  gpg --batch --armor --export "$fpr" > "$keyfile.pub.asc"
  gh secret set APT_SIGNING_KEY --repo "$repo" --env release < "$tmp/secret.asc"
  ok "secret set; fingerprint $fpr"
  backup="$keyfile.secret.asc.gpg"
  echo "  Backup of the private key, encrypted with a passphrase you choose now"
  echo "  (keep file and passphrase apart, e.g. in your password manager):"
  gpg --pinentry-mode loopback --symmetric --cipher-algo AES256 --armor -o "$backup" "$tmp/secret.asc"
  gpgconf --kill gpg-agent 2>/dev/null || true
  rm -rf "$GNUPGHOME"
  ok "backup: $backup"
  ok "public key: $keyfile.pub.asc (the pipeline publishes it as mkagentbox.asc)"
fi

step "5. Rulesets"
ruleset() {   # name, JSON body on stdin: created or updated
  local body id
  body="$(cat)"
  id="$(gh api "repos/$repo/rulesets" --jq ".[] | select(.name == \"$1\") | .id")"
  if [ -n "$id" ]; then put PUT "repos/$repo/rulesets/$id" <<< "$body"
  else put POST "repos/$repo/rulesets" <<< "$body"; fi
  ok "ruleset '$1'"
}
# integration_id 15368: the checks must come from GitHub Actions.
ruleset main <<'JSON'
{
  "name": "main",
  "target": "branch",
  "enforcement": "active",
  "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
  "bypass_actors": [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}],
  "rules": [
    {"type": "deletion"},
    {"type": "non_fast_forward"},
    {"type": "pull_request", "parameters": {
      "required_approving_review_count": 0, "dismiss_stale_reviews_on_push": false,
      "require_code_owner_review": false, "require_last_push_approval": false,
      "required_review_thread_resolution": false, "allowed_merge_methods": ["merge", "squash", "rebase"]}},
    {"type": "required_status_checks", "parameters": {
      "strict_required_status_checks_policy": false, "do_not_enforce_on_create": false,
      "required_status_checks": [
        {"context": "test", "integration_id": 15368},
        {"context": "lint", "integration_id": 15368},
        {"context": "test (bash 3.2)", "integration_id": 15368},
        {"context": "install (24.04)", "integration_id": 15368},
        {"context": "install (26.04)", "integration_id": 15368}]}}
  ]
}
JSON
ruleset "release tags" <<'JSON'
{
  "name": "release tags",
  "target": "tag",
  "enforcement": "active",
  "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
  "bypass_actors": [],
  "rules": [{"type": "update"}, {"type": "deletion"}]
}
JSON

step "6. Immutable releases, vulnerability reporting, secret scanning"
gh api --silent -X PUT "repos/$repo/immutable-releases" && ok "immutable releases" \
  || echo "  ! not set: Settings → General → Releases → 'Enable release immutability'"
gh api --silent -X PUT "repos/$repo/private-vulnerability-reporting" && ok "private vulnerability reporting" \
  || echo "  ! not set: Settings → Advanced Security → 'Private vulnerability reporting'"
put PATCH "repos/$repo" <<'JSON' && ok "secret scanning with push protection" \
  || echo "  ! not set: Settings → Advanced Security → 'Secret Protection'"
{"security_and_analysis": {"secret_scanning": {"status": "enabled"},
                           "secret_scanning_push_protection": {"status": "enabled"}}}
JSON

step "Done. Left to do in the browser:"
cat <<EOF
  Renovate: open https://github.com/apps/renovate → Install (or Configure) →
  "Only select repositories" → $repo → Install. It uses renovate.json from
  the repository; its pull requests need the same green checks.
EOF
