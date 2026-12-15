"""mkagentbox: create, update and refresh per-project agent setups."""

from __future__ import annotations

import argparse
import calendar
import contextlib
import io
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from mkagentbox import VERSION, confluence, gitignore, models, state
from mkagentbox.agents import AGENTS, Agent, for_start_script
from mkagentbox.agents.base import SECRET_FILE
from mkagentbox.endpoints import ENDPOINTS
from mkagentbox.files import read_header_var
from mkagentbox.state import WORKSPACE_DIRNAME, Setup
from mkagentbox.ui import (
    Abort,
    ask,
    ask_secret,
    bold,
    choose,
    dim,
    info,
    ok,
    printable,
    warn,
)

DESCRIPTION = """\
Generates a Docker sandbox per project and LLM endpoint in which a coding agent
works autonomously, without asking for approval. The container only sees
<target>/agent-space (mounted as /workspace); network, credentials and root
inside the container are NOT restricted.

commands:
  new <agent> <target>    interactive: endpoint, token, default model, optional Atlassian
  token <path>...         enter a new token for the endpoint (input hidden, checked
                          against the endpoint, stored in the setup folder)
  atlassian <path>...     connect, change or remove Atlassian (Confluence + Jira)
  update <path>...        regenerate setups with this version (non-interactive)
  refresh <path>...       reload the endpoint's model list and choose the default
                          model (Enter keeps the current one)
  web                     list the running browser servers (./start-… web), their
                          addresses, autostart and old images
  autoupdate <script>     run by the start scripts on every start: update to this
                          version if newer, reload the model list once a day
  <path> is a start script or a folder (= every generated start-*.sh in it)

Tokens are entered when asked (hidden), never as a command line argument or
environment variable; they are stored in <setup folder>/agent.secret (mode 600).

agents:     opencode | hermes
endpoints:  1 TrustedTokens   2 OpenRouter   3 GitHub Copilot (device login, no token)

environment (optional):
  MKAGENTBOX_AUTO_UPDATE
                     0: the start scripts do not update their setup (autoupdate)
  NO_COLOR           plain output
"""


# --- shared steps ---------------------------------------------------------------
def load_model_ids(agent: Agent, s: Setup, token: str | None) -> list[str]:
    """The endpoint's models, or the Copilot catalog ([] if unreachable)."""
    e = s.endpoint
    if e.is_copilot:
        info(f"Loading the GitHub Copilot model catalog from {models.MODELS_DEV_URL} ...")
        ids = models.copilot_models()
        if ids:
            ok(f"{len(ids)} Copilot models in the catalog {dim('(availability depends on your Copilot plan/org policy)')}")
        else:
            warn("Copilot model catalog not available.")
        return ids
    info(f"Loading model list from {e.base_url}/models ...")
    try:
        ids = models.endpoint_models(e, token or "")
    except models.FetchError as exc:
        raise Abort(f"Model list could not be loaded (check network/VPN; a new token: "
                    f"mkagentbox token {agent.start_script(s)}): {exc}") from exc
    return checked_ids(ids)


def checked_ids(ids: list[str]) -> list[str]:
    if not ids:
        raise Abort("No models found in the response.")
    ok(f"{len(ids)} models found.")
    return ids


def choose_default(agent: Agent, ids: list[str], previous: str) -> str:
    """The default model from ids; previous is preselected, Enter keeps it."""
    current = ids.index(previous) if previous in ids else None
    if previous and current is None:
        warn(f"Default model '{previous}' is no longer offered – please choose a new one.")
    idx = choose(f"Which should be the default model for this {agent.title} instance?", ids,
                 "Default model (number): ", default=current)
    if idx is None:
        raise Abort("No default model selected.")
    ok(f"Default model: {bold(ids[idx])}" + (f" {dim('(unchanged)')}" if idx == current else ""))
    return ids[idx]


def pick_models(agent: Agent, s: Setup, token: str | None, previous: str = "",
                ids: list[str] | None = None) -> tuple[list[str], str]:
    """(model ids, default). previous: the current default (refresh) – preselected
    in the menu, Enter keeps it. ids: the endpoint's models if already loaded
    (ask_token)."""
    ids = checked_ids(ids) if ids is not None else load_model_ids(agent, s, token)
    if ids:
        return ids, choose_default(agent, ids, previous)
    if not agent.copilot_needs_default:
        info(f"No default model set – choose one in {agent.title} after the login.")
        return [], ""
    answer = ask("Copilot model id (as shown after the login): ")
    if not answer or not models.VALID_ID.match(answer):
        raise Abort("No valid model id entered.")
    return [], answer


def ask_token(agent: Agent, s: Setup) -> tuple[str, list[str]]:
    """Ask for the endpoint token (hidden input) and check it by loading the
    endpoint's model list; asks again until it works. Enter keeps a stored
    token. Returns (token, model ids)."""
    e = s.endpoint
    stored = agent.stored_token(s)
    print(f"\n{bold(f'Token for {e.name}')} {dim('(input hidden)')}")
    while True:
        answer = ask_secret("Token (Enter = keep the stored one): " if stored else "Token: ")
        if answer is None or not (answer or stored):
            raise Abort("No token entered.")
        token = answer or stored or ""
        info(f"Checking the token: {e.base_url}/models ...")
        try:
            return token, models.endpoint_models(e, token)
        except models.FetchError as exc:
            warn(f"That did not work (wrong token, or no network/VPN?): {exc}")


def require_token(agent: Agent, s: Setup) -> tuple[str | None, list[str] | None]:
    """refresh: the stored token; without one it is asked for (and stored).
    (None, None) for GitHub Copilot. Model ids only if they were loaded."""
    if not agent.token_required(s.endpoint):
        return None, None
    token = agent.stored_token(s)
    if token:
        return token, None
    warn(f"No token stored for {s.endpoint.name}.")
    token, ids = ask_token(agent, s)
    agent.store_token(s, token)
    ok(f"Token stored: {agent.setup_dirname(s.endpoint)}/{SECRET_FILE}")
    return token, ids


def update_token(agent: Agent, s: Setup) -> bool:
    """update: the stored token is kept. False if there is none."""
    if not agent.token_required(s.endpoint) or agent.stored_token(s):
        return True
    warn(f"No token stored for {s.endpoint.name}. Store it: mkagentbox token {agent.start_script(s)}")
    return False


def ask_site(current: str = "") -> str:
    """Ask for the Atlassian site; asks again on invalid input. Enter keeps
    current; "none" removes it. Returns the normalized site ("" = none)."""
    print(f"\n{bold('Connect Atlassian Cloud – Confluence + Jira, via Atlassian’s MCP server?')}")
    print(dim("The write tools are hidden from the agent: that prevents accidental writes,\n"
              "not those of a misled agent (the login itself can write; see SECURITY.md)."))
    if current:
        print(f"Currently connected: {current}")
    prompt = ("Site (Enter = keep, none = remove): " if current
              else "Site, e.g. yourcompany.atlassian.net (empty = no): ")
    while True:
        answer = ask(prompt)
        if answer is None or (not answer and current):
            return current
        site = confluence.normalize_site(answer)
        if site is not None:
            return site
        warn(f"Not a Confluence Cloud site: {answer} (expected <name>.atlassian.net, or empty)")


def ask_confluence(agent: Agent, s: Setup) -> str:
    site = ask_site()
    if site:
        ok(f"Atlassian (Confluence + Jira): {site} {dim(f'(write tools hidden; log in once: ./{agent.start_name(s.endpoint)} confluence-login)')}")
    else:
        info("Atlassian (Confluence + Jira): not connected.")
    return site


def summary(agent: Agent, s: Setup, repo: Path | None) -> None:
    e = s.endpoint
    model = f"{e.provider_id}/{s.default_model}" if s.default_model else "<choose after the login>"
    start = agent.start_name(e)
    print(f"""
{bold('Done!')} The {agent.title} box for this project is set up.

  Endpoint:       {e.name}
  Default model:  {model}
  Workspace:      {s.workspace}   {dim('(the only project mount -> /workspace)')}
  Setup:          {agent.setup_dirname(e)}/   {dim('(config, secrets, Dockerfile; gitignored)')}

{bold('Bounded:')}     the agent only sees {WORKSPACE_DIRNAME} (+ its own state), no other host path.
{bold('Not bounded:')} network (full egress, incl. VPN/intranet), root/sudo inside the
             container, host resources, credentials inside the container.
""")
    login = agent.summary_login(s)
    if login:
        print(login + "\n")
    if s.confluence_site:
        print(f"""{bold(f'Atlassian – Confluence + Jira ({s.confluence_site}, write tools hidden) – log in once:')}
  ./{start} confluence-login
  {dim('Log in in your browser (SSO/2FA). The browser then fails to open http://127.0.0.1:…/callback?… –')}
  {dim('copy that address and paste it into the terminal where confluence-login waits.')}
  {dim('The write tools are hidden from the agent: that prevents accidental writes, not those of')}
  {dim('a misled agent (the login itself can write). Page and issue contents go to the LLM provider.')}
""")
    if agent.token_required(e):
        print(f"{bold('Token:')}  stored in {agent.setup_dirname(e)}/{SECRET_FILE} (mode 600); "
              f"a new one: mkagentbox token {start}")
    print(agent.summary_start(s))
    print(f"\n{dim('Models:')} mkagentbox refresh {start}   {dim('Newer generator:')} mkagentbox update {start}")
    if repo:
        print(dim(f"Git: {WORKSPACE_DIRNAME}/, {agent.setup_dirname(e)}/ and {start} are listed in {repo}/.gitignore."))


# --- commands -------------------------------------------------------------------
def cmd_new(agent_name: str, target_arg: str) -> None:
    agent = AGENTS[agent_name]
    target = Path(os.path.abspath(os.path.expanduser(target_arg)))
    (target / WORKSPACE_DIRNAME).mkdir(parents=True, exist_ok=True)
    info(f"Target folder: {bold(str(target))}")
    info(f"Agent workspace: {bold(str(target / WORKSPACE_DIRNAME))} {dim('(only project mount)')}")

    idx = choose("Which endpoint do you want to use?", [e.menu for e in ENDPOINTS])
    if idx is None:
        raise Abort("No endpoint selected.")
    e = ENDPOINTS[idx]
    s = Setup(agent.name, target, e)
    ok(f"Endpoint: {e.name}")
    ok(f"Setup folder: {agent.setup_dirname(e)}/   Start script: {agent.start_name(e)}")

    token, ids = ask_token(agent, s) if agent.token_required(e) else (None, None)

    s.models, s.default_model = pick_models(agent, s, token, ids=ids)
    s.models_checked = int(time.time())
    if agent.supports_confluence:
        s.confluence_site = ask_confluence(agent, s)

    agent.write_all(s)
    if token:
        agent.store_token(s, token)
    repo = gitignore.ensure(target, agent.gitignore_names(s))
    summary(agent, s, repo)


def scripts_in(folder: Path) -> list[tuple[Agent, Path]]:
    """Generated start scripts in folder, one per setup."""
    found = []
    for f in sorted(folder.iterdir()):
        a = for_start_script(f.name) if f.is_file() else None
        if a is not None and a.is_generated(f):
            found.append((a, f))
    return found


def collect(paths: list[str]) -> list[tuple[Agent, Path]]:
    found: list[tuple[Agent, Path]] = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            scripts = scripts_in(p)
            if not scripts:
                raise Abort(f"No generated start script (start-<agent>-<endpoint>.sh) found in {p}.")
            found += scripts
        else:
            agent = for_start_script(p.name)
            if agent is None or not agent.is_generated(p):
                raise Abort(f"{p} is not a start script generated by mkagentbox (start-<agent>-<endpoint>.sh).")
            found.append((agent, p))
    return found


def each_setup(paths: list[str]) -> Iterator[tuple[Agent, Path, Setup]]:
    """refresh, token, atlassian: every setup of paths, loaded one by one."""
    for agent, script in collect(paths):
        print()
        s = agent.load(script)
        info(f"Setup: {bold(script.name)} in {s.target}")
        yield agent, script, s


def cmd_update(paths: list[str]) -> None:
    targets = collect(paths)
    missing = 0
    for agent, script in targets:
        print()
        s = agent.load(script)
        prev = s.previous_version or "?"
        info(f"Setup: {bold(script.name)} in {s.target} {dim(f'(generator {prev} -> {VERSION})')}")
        if not s.default_model and s.models:
            s.default_model = s.models[0]
            warn(f"No default model found – using {s.default_model}.")
        agent.write_all(s)
        missing += not update_token(agent, s)
        gitignore.ensure(s.target, agent.gitignore_names(s))
        ok(f"Updated: {agent.start_name(s.endpoint)} · {len(s.models)} model(s) · default {s.default_model or '-'}")
    print(f"\n{bold('Done!')} {len(targets)} setup(s) updated to generator version {VERSION}.")
    if missing:
        print(f"""
{bold(f'{missing} setup(s) without a stored token.')} Store it once:
  mkagentbox token <start script>""")


def cmd_refresh(paths: list[str]) -> None:
    count = 0
    for agent, _, s in each_setup(paths):
        count += 1
        if s.endpoint.is_copilot:
            info(f"GitHub Copilot: {agent.title} loads the model list itself – nothing to refresh.")
            continue
        token, ids = require_token(agent, s)
        old = set(s.models)
        s.models, s.default_model = pick_models(agent, s, token, previous=s.default_model, ids=ids)
        for m in sorted(set(s.models) - old):
            print(f"  + {m}")
        for m in sorted(old - set(s.models)):
            print(f"  - {m}")
        if set(s.models) == old:
            info("No changes in the model list.")
        s.models_checked = int(time.time())
        agent.write_config(s)
        state.save(s, agent.setup_dir(s))
    print(f"\n{bold('Done!')} Model list refreshed for {count} setup(s).")


def cmd_token(paths: list[str]) -> None:
    for agent, script, s in each_setup(paths):
        if not agent.token_required(s.endpoint):
            info(f"GitHub Copilot needs no token – log in with: ./{script.name} copilot-login")
            continue
        token, _ = ask_token(agent, s)
        if agent.store_token(s, token):
            ok(f"Token stored: {agent.setup_dirname(s.endpoint)}/{SECRET_FILE} "
               f"{dim('(mode 600, not visible to the container; used from the next start)')}")
        else:
            ok("Token unchanged.")


def cmd_atlassian(paths: list[str]) -> None:
    for agent, script, s in each_setup(paths):
        if not agent.supports_confluence:
            warn(f"Atlassian is not supported for {agent.title} yet.")
            continue
        site = ask_site(s.confluence_site)
        if site == s.confluence_site:
            ok(f"Atlassian (Confluence + Jira): {site or 'not connected'} {dim('(unchanged)')}")
            continue
        s.confluence_site = site
        agent.write_all(s)
        if site:
            ok(f"Atlassian (Confluence + Jira): {site} {dim(f'(write tools hidden; log in once: ./{script.name} confluence-login)')}")
        else:
            ok("Atlassian (Confluence + Jira): removed.")


# --- autoupdate (called by the start scripts) -----------------------------------
MODELS_CHECK_INTERVAL = 24 * 3600


def version_tuple(v: str) -> tuple[int, ...] | None:
    return tuple(int(x) for x in v.split(".")) if re.fullmatch(r"\d+(\.\d+)*", v) else None


def is_newer(a: str, b: str) -> bool:
    """True if version a > version b; False if either is not a plain x.y.z."""
    ta, tb = version_tuple(a), version_tuple(b)
    if ta is None or tb is None:
        return False
    n = max(len(ta), len(tb))
    return ta + (0,) * (n - len(ta)) > tb + (0,) * (n - len(tb))


def autoupdate_generator(script: Path) -> None:
    """Regenerate the setup if this mkagentbox is newer than its generator."""
    generated = read_header_var(script, "GENERATOR_VERSION") or ""
    if not is_newer(VERSION, generated):
        return
    info(f"mkagentbox {VERSION} is installed, this setup is from {generated} – updating it ...")
    log = io.StringIO()
    try:
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            cmd_update([str(script)])
    except Abort as exc:
        print("\n".join(log.getvalue().splitlines()[-10:]))
        warn(f"The update failed ({exc}) – starting the setup as it is. By hand: mkagentbox update {script}")
        return
    ok(f"Setup updated to {VERSION}.")


def autoupdate_models(agent: Agent, script: Path) -> None:
    """At most once a day: reload the endpoint's model list without asking.
    The default model is kept; if it is gone, nothing changes (needs a choice:
    mkagentbox refresh). Offline or without a token: skipped silently."""
    s = agent.load(script)
    token = agent.stored_token(s)
    if s.endpoint.is_copilot or not token or time.time() - s.models_checked < MODELS_CHECK_INTERVAL:
        return
    try:
        ids = models.endpoint_models(s.endpoint, token, timeout=3)
    except models.FetchError:
        return
    if not ids:
        return
    s.models_checked = int(time.time())
    if set(ids) != set(s.models):
        if s.default_model and s.default_model not in ids:
            warn(f"Default model '{s.default_model}' is no longer offered. Choose another: mkagentbox refresh {script}")
        else:
            added, removed = sorted(set(ids) - set(s.models)), sorted(set(s.models) - set(ids))
            s.models = ids
            agent.write_config(s)
            ok("Model list updated: " + ", ".join([f"+{m}" for m in added] + [f"-{m}" for m in removed]))
    state.save(s, agent.setup_dir(s))


WEB_IMAGE_MAX_AGE_DAYS = 7


def cmd_web() -> None:
    """List the browser servers the start scripts started (`web`), by their label."""
    fmt = '{{.ID}}\t{{.Label "mkagentbox.web"}}\t{{.Label "mkagentbox.setup"}}\t{{.Ports}}'
    try:
        out = subprocess.run(["docker", "ps", "--filter", "label=mkagentbox.web", "--format", fmt],  # noqa: S603, S607 - fixed command, docker from PATH
                             capture_output=True, text=True, check=True).stdout
    except FileNotFoundError as exc:
        raise Abort("docker is not installed.") from exc
    except subprocess.CalledProcessError as exc:
        raise Abort(f"docker ps failed: {exc.stderr.strip()}") from exc
    # The setup path comes last but one; split from both ends, it may hold tabs.
    rows = [(*line.split("\t", 2)[:2], *line.split("\t", 2)[2].rsplit("\t", 1))
            for line in out.splitlines() if line.count("\t") >= 3]
    if not rows:
        info("No browser servers running. Start one: ./start-<agent>-<endpoint>.sh web")
        return
    details = web_details([row[0] for row in rows])
    for cid, host, setup, ports in sorted(rows, key=lambda r: r[2]):
        port = re.search(r"127\.0\.0\.1:(\d+)->", ports)
        address = f"http://{host}:{port.group(1)}/" if port else "(no port)"
        policy, created = details.get(cid, ("", None))
        autostart = "  (autostart)" if policy == "unless-stopped" else ""
        print(f"{bold(printable(address))}  {printable(setup)}{autostart}")
        # The image is only updated when the start script starts the server;
        # docker's restarts (autostart) keep the container and its image.
        days = int((time.time() - created) // 86400) if created is not None else 0
        if days >= WEB_IMAGE_MAX_AGE_DAYS:
            print(f"    ! Image last checked for updates {days} days ago – to update: ./start-… stop, then web")
    print(dim("A login link: ./start-… web in that project folder; stop: ./start-… stop"))


def web_details(ids: list[str]) -> dict[str, tuple[str, float | None]]:
    """Restart policy and creation time (epoch) of the server containers by
    their id as `docker ps` shows it; nothing for those docker cannot inspect."""
    fmt = "{{.Id}}\t{{.HostConfig.RestartPolicy.Name}}\t{{.Created}}"
    try:
        out = subprocess.run(["docker", "container", "inspect", "-f", fmt, *ids],  # noqa: S603, S607 - fixed command, docker from PATH
                             capture_output=True, text=True, check=False).stdout
    except OSError:
        return {}
    details: dict[str, tuple[str, float | None]] = {}
    for line in out.splitlines():
        full_id, policy, created = (line.split("\t") + ["", ""])[:3]
        try:
            when: float | None = calendar.timegm(time.strptime(created[:19], "%Y-%m-%dT%H:%M:%S"))
        except ValueError:
            when = None
        for cid in ids:
            if cid and full_id.startswith(cid):
                details[cid] = (policy, when)
    return details


def cmd_autoupdate(path: str) -> int:
    """Run by every start script before it starts the container. Returns 0 if
    the start script was rewritten (the caller then re-executes it), else 1.
    Never fails the start: errors become warnings. All output on stdout, so the
    start script can drop stderr (an older mkagentbox without this command)."""
    script = Path(path)
    agent = for_start_script(script.name)
    if agent is None or not agent.is_generated(script):
        return 1
    before = script.read_bytes()
    with contextlib.redirect_stderr(sys.stdout):
        try:
            autoupdate_generator(script)
            # A setup from a newer generator is left alone (no downgrade).
            if not is_newer(read_header_var(script, "GENERATOR_VERSION") or "", VERSION):
                autoupdate_models(agent, script)
        except Exception as exc:   # noqa: BLE001 – the agent must start anyway
            warn(f"Automatic update skipped: {exc}")
    return 0 if not script.is_file() or script.read_bytes() != before else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mkagentbox", description=DESCRIPTION,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="command", metavar="command")
    p_new = sub.add_parser("new", help="create a setup (interactive)")
    p_new.add_argument("agent", choices=sorted(AGENTS))
    p_new.add_argument("target", help="project folder (created if missing)")
    for name, help_text in (("token", "enter a new token (hidden input)"),
                            ("atlassian", "connect, change or remove Atlassian (Confluence + Jira)"),
                            ("update", "regenerate setups (non-interactive)"),
                            ("refresh", "reload the model list, choose the default model")):
        sub.add_parser(name, help=help_text).add_argument("paths", nargs="+", metavar="path")
    sub.add_parser("web", help="list the running browser servers, their addresses and autostart")
    p_au = sub.add_parser("autoupdate", help="run by the start scripts: update the setup to this version, "
                                             "refresh the model list once a day")
    p_au.add_argument("script")
    return parser


def run_command(args: argparse.Namespace) -> int | None:
    """Runs the chosen command; None: no command given."""
    commands: dict[str, Callable[[], object]] = {
        "new": lambda: cmd_new(args.agent, args.target),
        "token": lambda: cmd_token(args.paths),
        "atlassian": lambda: cmd_atlassian(args.paths),
        "update": lambda: cmd_update(args.paths),
        "refresh": lambda: cmd_refresh(args.paths),
        "web": cmd_web,
    }
    if args.command == "autoupdate":
        return cmd_autoupdate(args.script)
    if args.command not in commands:
        return None
    commands[args.command]()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        code = run_command(args)
    except Abort as exc:
        print(f"✗ Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    if code is None:
        parser.print_help()
        return 1
    return code
