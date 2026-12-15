# Endpoint token: only from agent.secret (mode 600, not mounted), never from
# the shell. GitHub Copilot has none: the agent keeps its own login.
if [ "$PROVIDER_SLUG" != "copilot" ]; then
  unset MKAGENTBOX_LLM_TOKEN
  if [ -f "$SETUP_DIR/agent.secret" ] && [ ! -L "$SETUP_DIR/agent.secret" ]; then
    MKAGENTBOX_LLM_TOKEN="$(cat -- "$SETUP_DIR/agent.secret")"
    export MKAGENTBOX_LLM_TOKEN
  fi
  [ -n "${MKAGENTBOX_LLM_TOKEN:-}" ] || die "no token stored – enter it once: mkagentbox token \"$0\""
fi
