# Image for all mkagentbox OpenCode setups (shared via the build hash in the tag).
# Base images are pinned by digest and updated with mkagentbox releases
# (Renovate, after a minimum age); the apt packages below are whatever Debian
# serves at build time.
FROM node:24-trixie@sha256:a9ccfa0a937cdfbe4d6ffe4ed62802b88bdb2fcaf3d4ab7ac300e6d3f006c70d

ENV DEBIAN_FRONTEND=noninteractive

# Basic setup; deliberately kept minimal, because the agent runs as root and
# can install things itself at any time (apt-get/pipx/npm/uv). Root is a
# deliberate decision, not an oversight – see AGENTS.md (AD-1).
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-pip python3-venv pipx \
      git curl wget ca-certificates build-essential \
      ripgrep jq vim less openssh-client unzip zip \
  && rm -rf /var/lib/apt/lists/*

# pipx installs (also the agent's) go to /usr/local/bin, which is on PATH.
ENV PIPX_HOME=/opt/pipx PIPX_BIN_DIR=/usr/local/bin

# uv: fast Python package manager, from the official image.
COPY --from=ghcr.io/astral-sh/uv:0.13.15@sha256:9e1afff0fa28872489c48436636abdb8b81f1a7cb4ad2052e73cb28b834f0027 /uv /uvx /usr/local/bin/

# The start script passes the release to install (the newest one that is a few
# days old, or a pinned version) on every build; a new release only rebuilds
# from this layer on. OpenCode 2 is the npm package @opencode/cli; OpenCode 1
# was opencode-ai (still used for 1.x pins).
# The postinstall script links the matching native binary into the package's
# bin/; the per-platform packages (~1 GB) are not needed afterwards.
# npm --before: OpenCode and every package it pulls in must be at least
# OPENCODE_MIN_AGE_DAYS old (0: no limit).
ARG OPENCODE_PACKAGE=@opencode/cli
ARG OPENCODE_VERSION=latest
ARG OPENCODE_MIN_AGE_DAYS=3
RUN case "$OPENCODE_MIN_AGE_DAYS" in ''|*[!0-9]*) echo "OPENCODE_MIN_AGE_DAYS: not a number" >&2; exit 1 ;; esac \
  && before="" \
  && if [ "$OPENCODE_MIN_AGE_DAYS" -gt 0 ]; then \
       before="--before=$(date -u -d "-${OPENCODE_MIN_AGE_DAYS} days" +%Y-%m-%dT%H:%M:%SZ)"; \
     fi \
  && npm install -g $before "${OPENCODE_PACKAGE}@${OPENCODE_VERSION}" \
  && rm -rf "$(npm root -g)/${OPENCODE_PACKAGE}/node_modules" \
  && opencode --version

# Mount points that the start script fills:
# /workspace      = project's agent-space (rw)
# /home/agent     = state volume (auth/history/caches)
# /opt/mkagentbox = opencode.json (read-only)
RUN mkdir -p /workspace /home/agent /opt/mkagentbox
WORKDIR /workspace

COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
# Without arguments to the start script, the OpenCode TUI runs.
CMD ["opencode"]
