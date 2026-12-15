# Endpoint token: only from agent.secret (mode 600, not mounted), never from
# the shell. GitHub Copilot has none: the agent keeps its own login.
if [ "$PROVIDER_SLUG" != "copilot" ]; then
  unset "$TOKEN_ENV_VAR"
  if [ -f "$SETUP_DIR/agent.secret" ] && [ ! -L "$SETUP_DIR/agent.secret" ]; then
    printf -v "$TOKEN_ENV_VAR" '%s' "$(cat -- "$SETUP_DIR/agent.secret")"
    export "${TOKEN_ENV_VAR?}"
  fi
  [ -n "${!TOKEN_ENV_VAR:-}" ] || die "no token stored – enter it once: mkagentbox token \"$0\""
fi
