#!/usr/bin/env bash
# Runs as root ON PURPOSE (architecture decision AD-1, see AGENTS.md):
# OpenCode must be able to install anything (apt-get, npm -g, pip) without
# sudo hurdles. Do not switch to the host uid. New files in the mounted
# workspace afterwards belong to root.
set -euo pipefail

# New files land in the bind-mounted workspace owned by root (the agent runs as
# root on purpose). With a permissive umask they are world-writable, so the host
# user who owns agent-space can edit/delete them despite the root ownership.
# Trade-off is acceptable: agent-space is expendable by design.
umask 0000

# Scratch directory for temporary work outside the project.
mkdir -p /tmp/opencode

export HOME=/home/agent
# Config lives outside the workspace (mounted read-only), so that agent-space
# really only contains project files. The only source of this path – the
# start script does not pass it through again via -e.
export OPENCODE_CONFIG=/opt/mkagentbox/opencode.json
# No self-update: it would only patch this throwaway container. The start
# script keeps the image current instead.
export OPENCODE_DISABLE_AUTOUPDATE=1

# Docker convention: if the first argument is an option (e.g. --version),
# treat it as an argument to opencode instead of a command.
if [ "$#" -gt 0 ] && [ "${1#-}" != "$1" ]; then
  set -- opencode "$@"
fi

exec "$@"
