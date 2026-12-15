# Image for all mkagentbox OpenCode setups (shared via the build hash in the tag).
FROM node:24-trixie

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
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

# The start script passes the release to install (the newest one that is a few
# days old, or a pinned version) on every build; a new release only rebuilds
# from this layer on. OpenCode 2 is the npm package @opencode/cli; OpenCode 1
# was opencode-ai (still used for 1.x pins).
# The postinstall script links the matching native binary into the package's
# bin/; the per-platform packages (~1 GB) are not needed afterwards.
ARG OPENCODE_PACKAGE=@opencode/cli
ARG OPENCODE_VERSION=latest
RUN npm install -g "${OPENCODE_PACKAGE}@${OPENCODE_VERSION}" \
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
