# mkagentbox

mkagentbox sets up a Docker sandbox per project in which a coding agent – [OpenCode](https://opencode.ai) or [Hermes Agent](https://hermes-agent.nousresearch.com) – works autonomously, without asking for approval. The container has access to a single project folder, `agent-space/`.

```bash
mkagentbox new opencode ~/projects/foo         # asks: LLM endpoint, token (hidden), default model
cd ~/projects/foo && ./start-opencode-openrouter.sh
```

In the browser instead of the terminal: `./start-…sh web` (address and login on the terminal, port on 127.0.0.1 only, with a password; `./start-…sh stop` ends it). `web --autostart` starts it again when the computer boots (see USAGE.md).

`new` asks for the token (the input is hidden and never lands in your shell history), checks it against the endpoint and stores it in the setup folder (`agent.secret`, readable by you only); the start script uses it from then on. A new token: `mkagentbox token <start script>`. GitHub Copilot needs no token: log in once with `./start-…sh copilot-login`.

The agent can still reach the network and see its own tokens: read [SECURITY.md](SECURITY.md) before you use it.

New to Docker, LLM endpoints or coding agents? Follow [Getting started](USAGE.md#getting-started) step by step.

## Requirements

- Ubuntu 24.04 or 26.04, Debian 12 (bookworm) or 13 (trixie) (other systems: see [USAGE.md](USAGE.md#installation-details))
- Docker
- A token for an LLM endpoint (TrustedTokens, OpenRouter), or a GitHub Copilot seat

## Install

Paste this into a terminal. It adds the signed apt repository (GitHub Pages) and installs mkagentbox:

<!-- install-begin: the pipeline runs exactly this block (.github/workflows/ci.yml, job verify) -->
```bash
( R=https://marcschuh.github.io/mkagentbox
sudo apt-get update -qq && sudo apt-get install -y -qq curl ca-certificates
sudo install -d -m 755 /etc/apt/keyrings
sudo curl -fsS -o /etc/apt/keyrings/mkagentbox.asc "$R/mkagentbox.asc"
printf 'Types: deb\nURIs: %s\nSuites: %s\nComponents: main\nArchitectures: all\nSigned-By: /etc/apt/keyrings/mkagentbox.asc\n' \
  "$R" "$(. /etc/os-release && echo "$VERSION_CODENAME")" | sudo tee /etc/apt/sources.list.d/mkagentbox.sources >/dev/null
sudo apt-get update && sudo apt-get install -y mkagentbox unattended-upgrades && mkagentbox --version )
```
<!-- install-end -->

Updates install themselves (automatic updates on Ubuntu and Debian via `unattended-upgrades`). Uninstall: `sudo apt remove mkagentbox`; for the apt setup it leaves behind, see [USAGE.md](USAGE.md#installation-details).

## More

- [USAGE.md](USAGE.md) – commands, endpoints, generated files
- [SECURITY.md](SECURITY.md) – what the container limits and what it doesn't
- [CONTRIBUTING.md](CONTRIBUTING.md) – development, pull requests, releases
- [CHANGELOG.md](CHANGELOG.md) · License: [MIT](LICENSE) (bundles [ruamel.yaml](https://sourceforge.net/projects/ruamel-yaml/), MIT)
