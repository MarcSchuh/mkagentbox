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

**Supply chain of the containers.** A hijacked release is usually found and pulled within days, so nothing new goes in at once:

- *Pinned:* the base images are pinned by tag and digest in mkagentbox (OpenCode: `node:24-trixie` and `ghcr.io/astral-sh/uv`; Hermes: `nousresearch/hermes-agent:v…`). A start never pulls a newer one: new images arrive with an mkagentbox release, after Renovate proposed them and the maintainer merged the change. Renovate proposes an image only once it is 3 days old; an update without a release timestamp (everything from ghcr.io, digest updates of `node`) waits until the maintainer approves it (CONTRIBUTING.md, "Supply chain").
- *Age gates:* new OpenCode releases reach the container only once they are 3 days old (`OPENCODE_MIN_AGE_DAYS`), and npm installs OpenCode and every package it pulls in as they were that many days before the build (`npm install --before`). If the age cannot be checked, the start script uses the local image; without one it stops rather than install an unchecked release. mkagentbox's own Python dependencies are locked (`uv.lock`) and updated only to releases that are 3 days old.
- *What remains:* the Debian packages the Dockerfiles install (`apt-get install`) are whatever Debian serves at build time; they are not pinned or aged. What the agent installs itself in the container (apt, npm, pip – it has root or sudo) is not checked at all. Security fixes in the base images reach you only with an mkagentbox release, so a release that lags leaves the containers on the older images. The overrides switch the pins off: `HERMES_IMAGE=<image>:<tag>` uses an image without a pin (checked for a newer version on every start), `OPENCODE_MIN_AGE_DAYS=0` drops both OpenCode age gates; `OPENCODE_VERSION` fixes the OpenCode version but npm still applies the minimum age to it and its dependencies.

**Browser mode** (`./start-…sh web`, see USAGE.md): the agent's server listens on a port published on `127.0.0.1` only, so other computers cannot connect. Other users of the same machine, web pages open in your browser and other containers on Docker's default network (including the agents of other setups) can reach the server, so a password is always required. It is generated per setup (`web.secret`, mode 600, not mounted) and passed to the container by name, which keeps it out of the process list. Hermes signs its login cookies with a separate random secret (`web.cookie-secret`, kept and passed the same way), so the password is not also a signing key. Like the LLM token, the agent inside can read it, and `docker inspect` shows both to anyone who may use Docker (which is root-equivalent anyway). OpenCode prints a one-time login link (valid for 5 minutes, once); Hermes shows the password once, when it is generated. Whoever is logged in to the browser UI controls the agent like you do in the terminal.

With **autostart** (`web --autostart`, off by default) Docker starts the server when the computer boots, also when nobody is logged in (rootless Docker: once lingering is on). It is then reachable all the time by everyone listed above, still on `127.0.0.1` only and with the password. It keeps running without image updates (no new base image, no new OpenCode or Hermes release, no minimum-age check) until `./start-…sh stop` and `web`. The token and the web password inside the container also only change then: a new token entered with `mkagentbox token` and a deleted `web.secret` do not take effect before; until then the old token and password keep working. `./start-…sh stop` removes the container and them with it.

**Atlassian (Confluence + Jira, optional):** the Atlassian login is stored where the agent can read it (OpenCode: its state volume; Hermes: `data/`). It is not limited to reading: Atlassian's MCP server grants the scopes it advertises. mkagentbox only hides the write tools from the agent (a list of tool names in the agent's config, which Hermes can edit itself). That prevents accidental writes, not deliberate ones by a misled agent, for example after it read a prepared page or issue. Everything the login can do in Confluence and Jira, the agent can do too – unless an **organization admin** blocks writing for Atlassian's MCP server: Atlassian Administration → **Connectors** → **Atlassian MCP server** → **Permissions**, set **Write** to blocked ([Configure Atlassian MCP server permissions](https://support.atlassian.com/security-and-access-policies/docs/configure-atlassian-mcp-server-permissions/)). That is the only limit enforced on Atlassian's side; it applies to every MCP client of the organization.

`mkagentbox update` and `refresh` do not follow symlinks in the setup folder's `data/` (which the container can write to), not even one swapped in while they run; they stop with an error instead. Neither do they print a default model from `data/config.yaml` that is not a valid model id (escape sequences could change your terminal); they ignore it.

The setup folder and Hermes' `data/` (history, the Copilot login) have mode 700: other local users cannot read them, whatever your umask. `new` creates them so, `update` and `refresh` restrict existing ones that belong to you. `agent-space/` keeps its mode (see above).

**The Debian package** is published to the apt repository on `marcschuh.github.io` (GitHub Pages). Its Release file names this repository's own Origin (`mkagentbox`), and the unattended-upgrades rule (`/etc/apt/apt.conf.d/51mkagentbox`) names all of the Release file's fields, so it matches exactly this repository. The apt pinning in `/etc/apt/preferences.d/mkagentbox` in addition keeps other packages of that host out: from it only mkagentbox is installed and upgraded with the normal priority, others are never upgraded from there. What remains: whoever can publish to that site (the owner's account or a stolen token with write access to its repository) runs code as root on every machine that updates, through the package's maintainer scripts. The pinning only protects against the other packages on that host.

**Software bill of materials:** each release carries a CycloneDX SBOM (`mkagentbox.cdx.json`). It covers only the package: mkagentbox and the ruamel.yaml bundled into it. It does not cover what runs in the containers: the base images are pinned (see above), but OpenCode, its npm dependencies and the Debian packages are installed when each setup builds its image, at a different time for every user, so no SBOM published with a release could describe them.

## Package and updates

The apt repository (<https://marcschuh.github.io/mkagentbox>) is signed with an OpenPGP key that only the release pipeline can use: a secret of the GitHub environment `release`, which only tags `v*` on `main` may use. Each GitHub release carries the `.deb`, the `.pyz`, a CycloneDX SBOM and `SHA256SUMS`; releases are immutable and tags `v*` cannot be moved. `unattended-upgrades` installs updates automatically (`/etc/apt/apt.conf.d/51mkagentbox`, see USAGE.md); delete that file to update by hand only.

## Reporting a vulnerability

Please report vulnerabilities privately: on GitHub, *Security → Report a vulnerability* in this repository (<https://github.com/MarcSchuh/mkagentbox/security/advisories/new>). Do not open a public issue for them.

Please include:

- the mkagentbox version (`mkagentbox --version`) and how you installed it (apt, `.pyz`, checkout);
- the agent and endpoint of the setup (e.g. OpenCode with OpenRouter), your OS and whether Docker runs rootless;
- what an attacker gains (for example: escapes `agent-space/`, reads a token, runs code on the host) and what they need for it;
- the steps to reproduce it, as small as possible;
- whether the problem is already known elsewhere (link, CVE).

Do not send real tokens, passwords or logs that contain them; replace them with placeholders.
