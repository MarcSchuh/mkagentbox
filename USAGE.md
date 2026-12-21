# Using mkagentbox

## Commands

```
mkagentbox new <opencode|hermes> <target>            interactive: endpoint, token, default model, Atlassian
mkagentbox token   <start-script|folder>...          enter a new token (hidden; Enter keeps the stored one)
mkagentbox atlassian <start-script|folder>...        connect, change or remove Atlassian (Enter keeps, none removes)
mkagentbox update  <start-script|folder>...          regenerate with this version; non-interactive
mkagentbox refresh <start-script|folder>...          reload the endpoint's model list; choose the default model (Enter keeps the current one)
mkagentbox web                                       list the running browser servers (see "Browser"), their addresses and autostart
mkagentbox autoupdate <start-script>                 run by the start scripts themselves (see "Setup updates")
```

A folder argument means every generated start script in that folder (`start-*.sh` files of your own are skipped).

**Token** (not for GitHub Copilot): `new` asks for it, `token` replaces it. The input is hidden, so the token never shows up on screen or in your shell history; it is checked against the endpoint (`GET /models`) before it is stored, and asked again if that fails. It is stored in the setup folder (`agent.secret`, mode 600, not mounted into any container). `refresh` asks for it if none is stored. The start scripts read it from `agent.secret` only and pass it into the container by name (`docker run -e MKAGENTBOX_LLM_TOKEN`), so it does not show up in the host's process list. No token is read from your shell's environment.

| Env var | Effect |
|---|---|
| `MKAGENTBOX_AUTO_UPDATE=0` | Start scripts skip `mkagentbox autoupdate` (no automatic setup update, no daily model list check). |
| `NO_COLOR` | Plain output. |

## Endpoints

| # | Slug | Endpoint | Token |
|---|---|---|---|
| 1 | `trustedtokens` | api.trustedtokens.eu (OpenAI-compatible) | yes |
| 2 | `openrouter` | openrouter.ai (OpenAI-compatible) | yes |
| 3 | `copilot` | GitHub Copilot, the agent's built-in provider | none (`copilot-login`) |

Each setup stores the token of its own endpoint, so setups for several endpoints need nothing extra at start.

- **Models:** For endpoints 1–2 the model list comes from the endpoint's `GET /models` and is pinned into the agent's config. The start scripts reload it once a day by themselves (see "Setup updates"); `refresh` does it right away and lets you switch the default model (the current one is preselected).
- **GitHub Copilot:**
  - Log in once per setup with `./start-…sh copilot-login` before the first chat. It is a device flow, so SSO/2FA happen in your browser. Hermes keeps the login in `data/.env` (`COPILOT_GITHUB_TOKEN`); a variable of that name in your shell is not passed into the container.
  - In OpenCode, `opencode.json` allows *only* the Copilot provider.
  - You need a Copilot Business or Enterprise seat. Of the two agents, only OpenCode is officially supported by GitHub.
- **Atlassian Cloud – Confluence + Jira** (OpenCode and Hermes, optional):
  - `new` asks for the site; add, change or remove it later with `mkagentbox atlassian <start script>`.
  - Uses Atlassian's remote MCP server. Agents only see its read/search tools (`confluence.READ_TOOLS`); the write tools are hidden. This protects against accidental writes, not against a misled agent (for example one that followed instructions on a prepared Confluence page or Jira issue): the limit is a list of tool names in the agent's config (Hermes: in `data/config.yaml`, which the agent can edit), while the login itself is not limited to reading. It is one of the credentials inside the container (see SECURITY.md); with it, the agent could call the write tools anyway.
  - The only limit on Atlassian's side: an **organization admin** can block writing for the MCP server. In Atlassian Administration, select **Connectors**, then **Atlassian MCP server**, tab **Permissions**, and set **Write** to blocked (Atlassian Support: [Configure Atlassian MCP server permissions](https://support.atlassian.com/security-and-access-policies/docs/configure-atlassian-mcp-server-permissions/)). This applies to every MCP client of the organization, not only to mkagentbox; **Edit details** blocks it for single apps (e.g. only Confluence). A blocked write tool then fails with "Access denied: Your organization admin has not authorized the write permission."
  - Log in with `./start-…sh confluence-login`; one login covers Confluence and Jira. It prints a URL; you log in in your browser (SSO/2FA), then paste the redirect address the browser fails to open (`http://127.0.0.1:…/callback?…`) into the waiting terminal.
  - Page and issue contents are sent to the LLM provider.

## Generated files

```
<target>/
  agent-space/                     the only project mount (/workspace), shared by all setups
  start-<agent>-<slug>.sh          start script; ./start-…sh --help lists all modes
  .mkagentbox-<agent>-<slug>/      gitignored ('*'); contents:
    setup.json                     generator state (endpoint, models, default, Atlassian site)
    Dockerfile                     OpenCode: own image. Hermes: local image on the official one (+ sudo)
    opencode.json | data/          agent config + state (Hermes: data/config.yaml)
```

| Agent | Image | Config | State |
|---|---|---|---|
| `opencode` | `mkagentbox-opencode` | `opencode.json`, mounted read-only | Docker volume `mkagentbox-opencode-state-<hash>-<slug>` |
| `hermes` | `mkagentbox-hermes` | `data/config.yaml` | `data/` → `/opt/data` |

- **Git:** Inside a git repo, `agent-space/`, the setup folder and the start script are added to `.gitignore` in a managed block (`# >>> mkagentbox >>>`).
- **Several endpoints in one target:** Run `new` once per endpoint. The setups coexist and share `agent-space/`.
- **Setup updates:** Every start script runs `mkagentbox autoupdate` before it starts the container (when mkagentbox is installed). With a newer mkagentbox than the one that generated the setup, it runs `mkagentbox update` on it and then starts the regenerated script. Since apt updates mkagentbox automatically, setups stay current without anything to do. Once a day it also reloads the endpoint's model list (not for GitHub Copilot): new models are added, removed ones dropped. The default model stays; if it is no longer offered, nothing changes and you are told to run `refresh`. Offline, or if anything fails, the setup starts as it is. It never downgrades. Turn it off: `MKAGENTBOX_AUTO_UPDATE=0`. Setups created before 5.3.0 need one manual `mkagentbox update` to get this.
- **Image updates:** The base images (Node/Debian and uv for OpenCode, the Hermes image) are pinned by digest and arrive with mkagentbox releases, not on every start: when an update brings new pins, the next start builds the image anew. The images of earlier pins stay on disk: list them with `docker image ls --filter 'reference=mkagentbox-*' --filter 'reference=nousresearch/hermes-agent'` and remove the ones you no longer need with `docker image rm`. OpenCode itself updates on every start:
  - OpenCode: checks npm (`@opencode/cli`) for a new release and rebuilds if there is one. A release must be at least 3 days old: until then the newest older one is used, so a hijacked release that npm pulls within days never reaches the container. `OPENCODE_MIN_AGE_DAYS=0` takes the newest release at once (any number of days works). Checking needs `curl` and `python3`. If the age cannot be checked (offline, npm not reachable, no `curl` or `python3`, or no release old enough), the start script uses the newest local image and says why; without a local image (first start, or after an update that changes the Dockerfile) it stops instead of installing an unchecked release. Then pin a version (`OPENCODE_VERSION=x.y.z`) or skip the check (`OPENCODE_MIN_AGE_DAYS=0`). npm installs OpenCode and its dependencies only as they were `OPENCODE_MIN_AGE_DAYS` days ago (`npm install --before`); a pinned version younger than that fails to install – add `OPENCODE_MIN_AGE_DAYS=0` for it. The Debian packages in the image are installed at build time, unpinned. OpenCode's own self-update (`/update`, `autoupdate`) is switched off in the container: it would only patch the throwaway container.
  - Hermes: uses the pinned image; a new Hermes release comes with an mkagentbox release.
  - Another version: `OPENCODE_VERSION=x.y.z`, or `HERMES_IMAGE=<image>:<tag>` – then without a pin: every start checks that tag for a newer image (`docker build --pull`). With a digest (`<image>:<tag>@sha256:…`) it stays fixed.
- **Copying text from OpenCode:** the start script turns OpenCode's mouse capture off, so your terminal selects and copies text as in any other program (GNOME Terminal: select, then Ctrl+Shift+C). Scroll with PageUp/PageDown. `OPENCODE_MOUSE=1 ./start-…sh` gives the mouse back to OpenCode; it then copies on its own via OSC 52, which GNOME Terminal does not support. (OpenCode 2 only; 1.x pins keep the mouse.)
- **OpenCode 1 vs. 2:** OpenCode 2 is published as the npm package `@opencode/cli`; the old package `opencode-ai` stays on 1.x. `opencode.json` stays in the V1 format, which OpenCode 2 reads unchanged. To stay on OpenCode 1, pin it: `OPENCODE_VERSION=1.19.6 ./start-…sh` (1.x pins are installed from `opencode-ai`). OpenCode 1 is deprecated: 7.0 drops 1.x pins and writes `opencode.json` in the V2 format.

## Browser

```
./start-<agent>-<endpoint>.sh web [--port N]   start this setup's server in the background, print its address
./start-<agent>-<endpoint>.sh web --autostart  the same, and start it again when the computer boots
./start-<agent>-<endpoint>.sh web --no-autostart   the same, without autostart again
./start-<agent>-<endpoint>.sh stop             stop it
```

- **OpenCode:** the OpenCode web UI (`opencode serve`). The start script prints a one-time login link (valid for 5 minutes); the browser stays logged in afterwards. `web` again prints a new link. Needs OpenCode 2 (no 1.x pin); the link needs `curl` on this computer.
- **Hermes:** the Hermes Webapp (Hermes Desktop in the browser), served by the Hermes gateway (`hermes gateway run`) in the server container. Its chat has a normal text field, so umlauts, dead keys and pasting work. Log in with user `mkagentbox` and the password the start script shows when it generates it; later `cat .mkagentbox-hermes-<endpoint>/web.secret`. The browser keeps the login, also across restarts of the server: Hermes signs its login cookies with a random secret of their own (`web.cookie-secret` in the setup folder, mode 600, not mounted), not with the password.
- **Who can reach it:** the port is published on `127.0.0.1` only, so other computers cannot connect. Other users of this computer, web pages open in your browser and other containers on Docker's default network (e.g. the agents of other setups) can reach the server, so a password is always required (both tools insist on it). It is generated once per setup and stored in the setup folder (`web.secret`, mode 600, not mounted); the start script passes it to the container by name.
- **Several setups at once:** each setup (project folder + agent + endpoint) has its own server container (`mkagentbox-web-<hash>-<agent>-<endpoint>`), port and host name, e.g. `http://acme-hermes-copilot-3f9a1c.localhost:41001/` next to `http://ag-hermes-copilot-b27e40.localhost:41002/` (folder name, agent, endpoint, a part of the project hash). Browsers resolve `*.localhost` to `127.0.0.1` themselves; the separate names keep the logins apart. If yours does not, use `127.0.0.1` instead.
- **Port:** chosen by Docker the first time, then kept in `web.port` and used again; if it is taken, another one is chosen. `web --port N` uses N (and fails if N is taken).
- **Terminal and browser together:** while the server runs, `./start-…sh` opens the terminal UI in the same container (OpenCode: the TUI as a client of the server; Hermes: also `--tui`), so both see the same sessions. Other commands (`run`, `chat -q`, `bash`, logins) start their own container as before. `--rebuild` waits until the server is stopped.
- **The server keeps running** after the terminal closes, until `./start-…sh stop`, a reboot (unless autostart is on, see below) or `docker stop`. It does not update itself: after `stop` and `web` it starts with the current image. `mkagentbox web` lists the running servers. If it does not come up, `web` shows the end of its log.
- **Autostart after a reboot** (off by default): `web --autostart` turns it on for this setup, `web --no-autostart` turns it off again, also for a running server. The setting is kept in the setup folder (`web.autostart`); a later `web` without either option uses it. With it on, the server container gets Docker's restart policy `unless-stopped` once it answers (a server that fails right at its start ends with its log, as without autostart), and Docker's daemon starts it again when the computer boots, and after a crash.
  - `./start-…sh stop` still stops it for good: it removes the container. The setting stays for the next `web`. A `docker stop` also keeps it stopped, across reboots too.
  - The port stays the same: with autostart the server always runs on a fixed port. If Docker picked the port (first start, or the kept one was taken), the start script restarts the new server once on that port (a server that already runs on such a port gets autostart only after `stop` and `web`). If the port is taken by something else at boot, the server does not come up; `web` starts it on a free one.
  - A restart by Docker runs without the start script: **no automatic update** of the setup (`mkagentbox autoupdate`), **no image update** (base image, OpenCode release) and **no minimum-age check**. The server keeps its image, environment (token, password) and port until `stop` and `web`; a new token from `mkagentbox token` also only arrives then. `mkagentbox web` marks servers with autostart and points out an image that was last checked for updates 7 or more days ago.
  - The project folder must be there at boot: Docker creates missing mount sources itself (as root), so a folder on a drive or an encrypted home that is only mounted later breaks the setup. Use autostart only for folders that are always available.
  - Docker starts at boot if its service is enabled (`systemctl is-enabled docker`, the default with Ubuntu's packages). Rootless Docker runs as your user's systemd service and only starts at boot with lingering on: `loginctl enable-linger <user>`.

## Installation details

What it sets up, the same way as any third-party apt repository:

| File | Content |
|---|---|
| `/etc/apt/keyrings/mkagentbox.asc` | public key the repository is signed with (the release pipeline signs it; the private key never leaves GitHub's secret store) |
| `/etc/apt/sources.list.d/mkagentbox.sources` | the repository `https://marcschuh.github.io/mkagentbox` for your release (`noble` or `resolute` on Ubuntu 24.04/26.04; `bookworm` or `trixie` on Debian 12/13) |

- **Where the packages come from:** every release on GitHub (`https://github.com/MarcSchuh/mkagentbox/releases`) carries the `.deb`, the `.pyz`, an SBOM and `SHA256SUMS`. The apt repository on GitHub Pages is built from these releases and signed by the release pipeline. No login is needed.
- **Automatic updates:** the package brings `/etc/apt/apt.conf.d/51mkagentbox`, which allows `unattended-upgrades` to install updates from this repository. Ubuntu and Debian then check daily and update mkagentbox in the background (log: `/var/log/unattended-upgrades/`), as long as automatic updates are on – Ubuntu's default, and on Debian set up by `unattended-upgrades` (`/etc/apt/apt.conf.d/20auto-upgrades`). The install block names `unattended-upgrades` explicitly: the package only recommends it, and apt silently skips a recommended package when it would need to upgrade an installed one first (seen on an Ubuntu 26.04 that was not up to date). Installed differently? Check with `command -v unattended-upgrade`; if it is missing: `sudo apt install unattended-upgrades`. To update by hand only, delete the file; package updates keep it deleted. The rule names all fields of the repository's Release file, so it covers exactly this repository. The package also brings `/etc/apt/preferences.d/mkagentbox` (apt pinning): from `marcschuh.github.io` only mkagentbox gets apt's normal priority, every other package gets priority 1. **Side effect for other packages from that host:** apt installs one of them only if no other source has it, and no longer upgrades an installed one from there (neither by hand nor automatically). If you need such a package, give it its own record in a file that sorts before ours, for example `/etc/apt/preferences.d/00-local` (`Package: <name>`, `Pin: origin "marcschuh.github.io"`, `Pin-Priority: 500`); `apt-cache policy <name>` shows the priority in effect.
- **Uninstall:** `sudo apt remove mkagentbox && sudo rm /etc/apt/keyrings/mkagentbox.asc /etc/apt/sources.list.d/mkagentbox.sources`
- **Scripted / non-interactive:** `scripts/setup-apt.sh` in this repo does the same (`--help`).

**Other systems and releases:** the program is one file, `/usr/bin/mkagentbox`, a Python zipapp that runs with any `python3` ≥ 3.11 (for example Debian testing/sid; on macOS from Homebrew or python.org – the Xcode command line tools only bring 3.9). Every [release](https://github.com/MarcSchuh/mkagentbox/releases) carries it as `mkagentbox.pyz` (check it against `SHA256SUMS`), and `scripts/build-pyz.sh` builds it as `dist/mkagentbox.pyz`; copy it anywhere and run `python3 mkagentbox.pyz …`.

