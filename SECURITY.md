# Security model

mkagentbox runs coding agents **without permission prompts**. The container limits what they can touch on the host, but not everything.

| Bounded | **Not** bounded |
|---|---|
| Host filesystem: only `agent-space/` (→ `/workspace`) plus the agent's own state | Network: full egress, including your VPN/intranet. This is no exfiltration boundary. |
| No Docker socket, no home mount, no published ports (except the browser mode, below) | Root (OpenCode, deliberately: it installs anything it needs) or passwordless sudo (Hermes) inside the container |
| | Credentials inside the container: tokens and logins are readable by the agent |
| | Host resources: no CPU/memory limits |

The LLM token is stored in the setup folder as `agent.secret` (mode 600). No container mounts that file, but the start script passes the token into the container, where the agent can read it. Anyone with read access to your home directory as you (or root) can read it too. mkagentbox asks for the token with hidden input, so it is neither shown nor written to your shell history; it never reads it from the environment.

Treat `agent-space/` as expendable. Every tool call the agent makes runs without confirmation.

**Do not run programs from `agent-space/` on the host without looking at them.** With root or sudo in the container, an agent can leave files there that belong to root on the host and carry the setuid bit; started on the host, such a program runs as root. Files created by OpenCode are also writable for every local user. On a shared machine, or if that matters to you, use [rootless Docker](https://docs.docker.com/engine/security/rootless/): then files from the container never belong to root on the host.

New OpenCode releases reach the container only once they are 3 days old (`OPENCODE_MIN_AGE_DAYS`), so a hijacked npm release is usually pulled before it is installed. If the age cannot be checked, the start script uses the local image; without one it stops rather than install an unchecked release (unless you set `OPENCODE_MIN_AGE_DAYS=0` or pin `OPENCODE_VERSION`). The Hermes image (`:latest` on Docker Hub) and the base images are used as soon as they are published.

**Browser mode** (`./start-…sh web`, see USAGE.md): the agent's server listens on a port published on `127.0.0.1` only, so other computers cannot connect. Other users of the same machine, web pages open in your browser and other containers on Docker's default network (including the agents of other setups) can reach the server, so a password is always required. It is generated per setup (`web.secret`, mode 600, not mounted) and passed to the container by name, which keeps it out of the process list. Like the LLM token, the agent inside can read it, and `docker inspect` shows both to anyone who may use Docker (which is root-equivalent anyway). OpenCode prints a one-time login link (valid for 5 minutes, once); Hermes shows the password once, when it is generated. Whoever is logged in to the browser UI controls the agent like you do in the terminal.

**Atlassian (Confluence + Jira, optional):** the Atlassian login is stored where the agent can read it (OpenCode: its state volume; Hermes: `data/`). It is not limited to reading: Atlassian's MCP server grants the scopes it advertises. mkagentbox only hides the write tools from the agent (a list of tool names in the agent's config, which Hermes can edit itself). That prevents accidental writes, not deliberate ones by a misled agent, for example after it read a prepared page or issue. Everything the login can do in Confluence and Jira, the agent can do too.

`mkagentbox update` and `refresh` do not follow symlinks in the setup folder's `data/` (which the container can write to), not even one swapped in while they run; they stop with an error instead.

## Package and updates

The apt repository (<https://marcschuh.github.io/mkagentbox>) is signed with an OpenPGP key that only the release pipeline can use: a secret of the GitHub environment `release`, which only tags `v*` on `main` may use. Each GitHub release carries the `.deb`, the `.pyz`, a CycloneDX SBOM and `SHA256SUMS`; releases are immutable and tags `v*` cannot be moved. `unattended-upgrades` installs updates automatically (`/etc/apt/apt.conf.d/51mkagentbox`, see USAGE.md); delete that file to update by hand only.

## Reporting a vulnerability

Please report vulnerabilities privately: on GitHub, *Security → Report a vulnerability* in this repository (<https://github.com/MarcSchuh/mkagentbox/security/advisories/new>). Do not open a public issue for them.
