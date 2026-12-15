#!/usr/bin/env bash
# Runs INSIDE the OpenCode container (start script: confluence-login).
# Usage: confluence-login.sh <site> <callback port>
#
# OpenCode's OAuth callback listens on 127.0.0.1 inside the container, so the
# browser's final redirect (to 127.0.0.1:<port> on the host) cannot reach it.
# This starts 'opencode mcp auth', prints the authorization URL and hands the
# redirect address the user pastes to the callback server via curl.
# Always a fresh login (logout first: an existing login would make OpenCode
# ask "re-authenticate?", which cannot be answered here).
set -uo pipefail

site="$1"; port="$2"
log="$(mktemp)"; resp="$(mktemp)"
strip_ansi() { sed 's/\x1b\[[0-9;?]*[A-Za-z]//g' "$@"; }

opencode mcp logout atlassian >/dev/null 2>&1 || true
opencode mcp auth atlassian </dev/null >"$log" 2>&1 &
pid=$!

# Wait for the authorization URL and the callback listener (max. 60 s).
auth_url=""
for _ in $(seq 1 120); do
  auth_url="$(strip_ansi "$log" | grep -o 'https://[^[:space:]]*authorize[^[:space:]]*' | head -n 1)"
  [ -n "$auth_url" ] && (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null && break
  if ! kill -0 "$pid" 2>/dev/null; then strip_ansi "$log"; exit 1; fi
  sleep 0.5
done
if [ -z "$auth_url" ]; then
  strip_ansi "$log"; echo "Error: OpenCode did not start the login." >&2
  kill "$pid" 2>/dev/null; exit 1
fi

cat <<EOT
==> Atlassian login (Confluence + Jira) for $site

1. Open this address in your browser, log in (SSO/2FA) and allow access to $site:

$auth_url

2. The browser then fails to open http://127.0.0.1:$port/... – that is expected.
   Copy that complete address from the address bar and paste it here.
EOT

url=""
while [ -z "$url" ]; do
  printf '\nRedirect address: '
  IFS= read -r url || { kill "$pid" 2>/dev/null; exit 1; }
  case "$url" in
    "http://127.0.0.1:$port/"*\?*|"http://localhost:$port/"*\?*) ;;
    *) echo "That is not it: the address starts with http://127.0.0.1:$port/ and contains ?code=..."; url="" ;;
  esac
done

if ! curl -sS -o "$resp" "http://127.0.0.1:$port/${url#*://*/}"; then
  echo "Error: could not hand the address to OpenCode." >&2; kill "$pid" 2>/dev/null; exit 1
fi
if grep -qi "failed" "$resp"; then
  echo "Error: OpenCode rejected the address (expired, or from an earlier attempt) – run confluence-login again." >&2
  kill "$pid" 2>/dev/null; exit 1
fi
if wait "$pid"; then
  echo "✓ Atlassian connected (Confluence + Jira). OpenCode refreshes the login itself from now on."
  echo "  The write tools are hidden from the agent; the login itself can write too."
else
  strip_ansi "$log" | tail -n 5
  echo "Error: login failed – run confluence-login again." >&2
  exit 1
fi
