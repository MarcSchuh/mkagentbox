# Changelog

Versions are tags `v<version>`; each one is published as a GitHub release and
in the apt repository (see CONTRIBUTING.md, "Releasing"). `scripts/release.sh`
turns "Unreleased" into the release's section.

## Unreleased

## 6.6.0 – 2026-12-21

- Debian 12 (bookworm) and Debian 13 (trixie) are supported like Ubuntu 24.04/26.04: the signed apt repository carries `bookworm` and `trixie` suites, the README install block and `scripts/setup-apt.sh` work there (unsupported codenames still take `--dist` and get the nearest suite suggested), and `unattended-upgrades` plus apt pinning work unchanged. The new suites are published with the next release tag.

## 6.5.0 – 2026-12-15

Brings this repository level with the upstream's 6.5.0. The same features, without the company-internal endpoints. Everything since 6.3.1:

- Browser mode: autostart after a reboot, off by default. `./start-…sh web --autostart` turns it on for this setup, `web --no-autostart` turns it off, also for a running server; the setting is kept in the setup folder (`web.autostart`), so a later `web` uses it.
  - It uses Docker's restart policy `unless-stopped`, set once the server answers. A server that fails right at its start still ends with its log, not in a restart loop. `./start-…sh stop` removes the container as before, so a stop stays a stop; the setting stays.
  - With autostart the server runs on a fixed port: a port Docker picks (first start, or the kept one is taken) can change when the container restarts, so the start script restarts the new server once on that port. `web.port`, `web` and `mkagentbox web` show the same address after a reboot.
  - A restart by Docker skips the start script: no automatic update, no image update, no minimum-age check; the server keeps its image until `stop` and `web`. `mkagentbox web` marks servers with autostart and points out images last checked for updates 7 or more days ago.
  - Rootless Docker only starts at boot with `loginctl enable-linger <user>` (USAGE.md).
  - SECURITY.md: with autostart the server is reachable from boot on, also without a logged-in user (local users and web pages in the browser, still `127.0.0.1` only and with the password); a new token or a deleted `web.secret` only reach it after `stop` and `web`.
- Container images are pinned by tag and digest: `node:24-trixie` and uv (now 0.13.15 instead of `latest`) for OpenCode, `nousresearch/hermes-agent:v1.0.2` for Hermes (was `:latest`). New images arrive with mkagentbox releases (Renovate proposes them once they are 3 days old), not on every start: the start scripts no longer run `docker build --pull` for them, and a Hermes setup with an image no longer rebuilds on every start. Every setup builds its image anew once after this update. `HERMES_IMAGE=<image>:<tag>` still works, then without a pin (checked with `--pull` on every start as before). npm installs OpenCode and all its dependencies only as they were `OPENCODE_MIN_AGE_DAYS` (3) days before the build (`npm install --before`); a pinned `OPENCODE_VERSION` younger than that now needs `OPENCODE_MIN_AGE_DAYS=0`. Renovate holds every update until it is 3 days old, also uv.lock updates (`exclude-newer`); a pull request that changes the package must raise the version (CI check `version bump`).
- Loading an endpoint's model list (`new`, `token`, `refresh`, the daily reload) no longer follows a redirect to another address (scheme, host or port) with the token: Python's urllib would have sent the `Authorization` header along. mkagentbox stops with an error naming both addresses instead; redirects within the same address are followed as before.
- The address of the models.dev catalog (GitHub Copilot's model list) can no longer be changed through the undocumented environment variable `MODELS_DEV_URL`.
- Hermes browser mode: the login cookies are signed with a random secret of their own (`web.cookie-secret` in the setup folder, mode 600, not mounted, passed to the container by name) instead of the web password. Existing setups get it on the next `./start-…sh web`. Everyone has to log in to the Hermes Webapp once more then.
- Start scripts: cleanups without a change in behaviour. They call `docker` directly (the `ENGINE` variable is gone); the token is passed as `MKAGENTBOX_LLM_TOKEN` by name; the `--rebuild` checks live in OpenCode's script, the only one with `--rebuild`.
- Debian package: the unattended-upgrades rule `51mkagentbox` names all fields the apt repository's Release file has (`site`, `origin`, `label`, `component`). New conffile `/etc/apt/preferences.d/mkagentbox`: from `marcschuh.github.io` only mkagentbox gets apt's normal priority, every other package from that host priority 1, so nothing else is ever installed or upgraded from there, neither automatically nor by hand.
- Install: the block in README.md and `scripts/setup-apt.sh` now install `unattended-upgrades` explicitly. The package only recommends it, and apt silently skips a recommended package that would need an upgrade of an installed one first – on an Ubuntu 26.04 that was not up to date, mkagentbox was installed without automatic updates and without a hint. Installed before? Check with `command -v unattended-upgrade`; if it prints nothing: `sudo apt install unattended-upgrades`. The package now also recommends `curl`: the first OpenCode start needs it to check the minimum release age.
- The setup folder and Hermes' `data/` (history, Copilot login) get mode 700, whatever the umask; `update` and `refresh` restrict existing ones. `agent-space/` is left as it is.
- Hermes: a default model in `data/config.yaml` that is not a valid model id is ignored with a warning instead of being printed as it is (the container can write that file; escape sequences would reach your terminal). When the container swaps a file in `data/` while `update`, `refresh` or the auto-update reads or writes it, mkagentbox stops with an error message instead of a traceback.
- Atlassian (Confluence + Jira): the CLI no longer calls the access read-only either. The question in `new` and `mkagentbox atlassian`, the messages after it and the start script's `--help` now say that the write tools are hidden from the agent, which prevents accidental writes, not those of a misled agent, because the login itself can write. USAGE.md and SECURITY.md name the only limit on Atlassian's side: an organization admin can block Write for Atlassian's MCP server.
- OpenCode: when the minimum-age check cannot read the npm registry's answer (an unexpected answer, a broken `python3`), the start script says so instead of "Found no OpenCode release that is at least 3 days old".
- CI: a secret scan of the history (gitleaks), a weekly dependency audit of `uv.lock` (pip-audit; runtime dependencies fail it, development dependencies only warn) and a license allowlist for the bundled dependencies (SBOM check).

## 6.3.1 – 2026-12-15

First public release on GitHub. mkagentbox was developed in an internal repository before; this version has the same features as its 6.3.1, except:

- Endpoints: TrustedTokens, OpenRouter and GitHub Copilot. The two company-internal proxy endpoints are not included.
- No migration of setups from the predecessor yolo-agent or from the earlier bash generators (`mkagentbox update` no longer renames or imports them), and no hints for options and environment variables that older versions used.
- Installation: a signed apt repository on GitHub Pages (<https://marcschuh.github.io/mkagentbox>), without login. Every release on GitHub carries the `.deb`, the `.pyz`, an SBOM and `SHA256SUMS`.
