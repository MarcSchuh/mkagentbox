"""Hermes Agent (hermes-agent.nousresearch.com): local image on top of
nousresearch/hermes-agent (sudo, write access to /workspace), state and
config.yaml in <setup>/data (bind mount, /opt/data)."""

from __future__ import annotations

import io
import re
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError
from ruamel.yaml.scalarstring import DoubleQuotedScalarString as DQ
from ruamel.yaml.scalarstring import LiteralScalarString

from mkagentbox import confluence
from mkagentbox.agents.base import Agent
from mkagentbox.endpoints import TOKEN_ENV, Endpoint
from mkagentbox.files import check_inside, read_text, template, write_text
from mkagentbox.state import Setup
from mkagentbox.ui import Abort, bold, dim, ok


def _pinned_base_image() -> str:
    """The base image is pinned in one place, the template's ARG default
    (Renovate updates it there)."""
    m = re.search(r"^ARG BASE_IMAGE=(\S+@sha256:[0-9a-f]{64})$", template("hermes/Dockerfile"), re.MULTILINE)
    if not m:
        raise RuntimeError("templates/hermes/Dockerfile: no ARG BASE_IMAGE pinned by digest")
    return m.group(1)


DEFAULT_IMAGE = _pinned_base_image()

# What Hermes is told about its environment (agent.system_prompt; ignored by
# Hermes when display.personality names a personality).
SYSTEM_PROMPT = """\
You run inside a disposable Docker container as user hermes with passwordless sudo; there are no approval prompts.
The project is /workspace (the agent-space folder of the user, bind-mounted from the host): read, create and change files there freely; your shell starts there.
You may install any software you need: sudo apt-get update && sudo apt-get install -y <package>; npm install -g <package> (goes to /opt/data/.local and persists); Python packages in a venv (python3 -m venv .venv).
Only /workspace and /opt/data survive a restart of the container; everything else is reset.
The network is not restricted (it includes the intranet/VPN of the host): do not send project data anywhere it does not need to go."""

HEADER = (
    "Created by mkagentbox; Hermes owns this file. mkagentbox (new/update/refresh) only maintains\n"
    "model, providers.<entry>, terminal.cwd, agent.system_prompt and mcp_servers.atlassian,\n"
    "and adds approvals.mode / security.protected_instruction_files if missing."
)


MANAGED_ENTRY_KEYS = ("name", "api", "api_key", "transport", "discover_models", "default_model", "models")


def _yaml() -> YAML:
    y = YAML()
    y.preserve_quotes = True
    y.width = 4096                      # never wrap long strings
    y.indent(mapping=2, sequence=4, offset=2)
    return y


def _flow(items: list[str]) -> CommentedSeq:
    seq = CommentedSeq(DQ(i) for i in items)
    seq.fa.set_flow_style()
    return seq


def _map(parent: CommentedMap, key: str) -> CommentedMap:
    """parent[key] as a mapping (replaces null/{} or a scalar)."""
    if not isinstance(parent.get(key), dict):
        parent[key] = CommentedMap()
    return parent[key]


class Hermes(Agent):
    name = "hermes"
    title = "Hermes"
    supports_confluence = True
    copilot_login_choice = "(wizard: GitHub Copilot -> 1. Login with GitHub)"
    copilot_login_note = "GitHub does not officially list Hermes as a client."

    def data_dir(self, s: Setup) -> Path:
        return check_inside(self.setup_dir(s) / "data", self.setup_dir(s))

    def _config_path(self, s: Setup) -> Path:
        return check_inside(self.data_dir(s) / "config.yaml", self.setup_dir(s))

    def _load(self, s: Setup) -> CommentedMap:
        path = self._config_path(s)
        try:
            text = read_text(path)
            data = _yaml().load(text) if text is not None else None
        except YAMLError as exc:
            # Not overwritten: config.yaml may hold the user's own settings.
            raise Abort(f"{path} is not valid YAML – fix it (or delete it to start over):\n{exc}") from exc
        if not isinstance(data, CommentedMap):
            data = CommentedMap()
            data.yaml_set_start_comment(HEADER)
        return data

    def entry(self, e: Endpoint) -> str:
        """Name of the providers: entry (= model.provider "custom:<entry>")."""
        return e.provider_id

    # --- models -----------------------------------------------------------------
    def current_default(self, s: Setup) -> str | None:
        model = self._load(s).get("model")
        return self.checked_model(s, str(model.get("default") or "")) if isinstance(model, dict) else None

    # --- config.yaml --------------------------------------------------------------
    def build_config(self, s: Setup, cfg: CommentedMap) -> CommentedMap:
        e = s.endpoint
        model = _map(cfg, "model")
        model["provider"] = "copilot" if e.is_copilot else f"custom:{self.entry(e)}"
        if s.default_model:
            model["default"] = DQ(s.default_model)

        # Only seeded – you may change them (e.g. approvals "smart"/"manual").
        _map(cfg, "approvals").setdefault("mode", DQ("off"))       # "off" = no prompts (= --yolo)
        # false: writing AGENTS.md/SOUL.md/... in the project needs no approval.
        _map(cfg, "security").setdefault("protected_instruction_files", False)

        terminal = _map(cfg, "terminal")
        terminal.setdefault("backend", DQ("local"))
        terminal["cwd"] = DQ("/workspace")          # also for the TUI (runs via the gateway)

        prompt = SYSTEM_PROMPT + ("\n" + self.confluence_prompt(s) if s.confluence_site else "")
        _map(cfg, "agent")["system_prompt"] = LiteralScalarString(prompt)

        if not e.is_copilot:
            # Pinned model list (discover_models: false) -> the model picker shows
            # exactly it; keep it current with `mkagentbox refresh`. Updated in
            # place, so comments on the entry survive.
            entry = _map(_map(cfg, "providers"), self.entry(e))
            for stale in [k for k in entry if k not in MANAGED_ENTRY_KEYS]:
                del entry[stale]
            entry["name"] = DQ(e.name)
            entry["api"] = e.base_url
            entry["api_key"] = DQ(f"${{{TOKEN_ENV}}}")    # from the container env (start script)
            entry["transport"] = "chat_completions"
            entry["discover_models"] = not s.models
            if s.models:
                entry["default_model"] = DQ(s.default_model)
                entry["models"] = _flow(s.models)
            else:
                entry.pop("default_model", None)
                entry.pop("models", None)

        servers = cfg.get("mcp_servers")
        if s.confluence_site:
            server = CommentedMap()
            server["url"] = DQ(confluence.MCP_URL)
            server["auth"] = "oauth"
            server["timeout"] = 120
            # Only the read and search tools are registered (fnmatch patterns).
            server["tools"] = CommentedMap(include=_flow(list(confluence.READ_TOOLS)))
            _map(cfg, "mcp_servers")[confluence.SERVER_NAME] = server
        elif isinstance(servers, dict):
            servers.pop(confluence.SERVER_NAME, None)
            if not servers:
                del cfg["mcp_servers"]
        return cfg

    def private_dirs(self, s: Setup) -> list[Path]:
        # data/: history, logins (COPILOT_GITHUB_TOKEN in .env).
        return [*super().private_dirs(s), self.data_dir(s)]

    def write_config(self, s: Setup) -> None:
        path = self._config_path(s)
        self.make_private_dirs(s)
        existed = path.exists()
        out = io.StringIO()
        _yaml().dump(self.build_config(s, self._load(s)), out)
        write_text(path, out.getvalue())
        ok(f"{'updated' if existed else 'written'}: {self.setup_dirname(s.endpoint)}/data/config.yaml"
           + (" (managed keys only, rest kept)" if existed else ""))

    # --- runtime files ----------------------------------------------------------
    def write_runtime(self, s: Setup) -> None:
        d = self.setup_dir(s)
        write_text(d / "Dockerfile", template("hermes/Dockerfile"))
        write_text(d / "cleanup-sessions.py", template("hermes/cleanup-sessions.py"))
        write_text(d / ".gitignore", "*\n")
        ok(f"written: {self.setup_dirname(s.endpoint)}/{{Dockerfile, cleanup-sessions.py, .gitignore}} "
           "(local image: official Hermes + sudo, write access to /workspace)")

    # --- start script -----------------------------------------------------------
    def copilot_help(self, s: Setup) -> str:
        return ("# GitHub Copilot login (once per project; needed before the first chat):\n"
                f"#   ./{self.start_name(s.endpoint)} copilot-login       Hermes' wizard: GitHub Copilot -> Login with GitHub;\n"
                "#   with SAML SSO open https://github.com/orgs/<ORG>/sso first. The token lands in\n"
                f"#   {self.setup_dirname(s.endpoint)}/data/.env (COPILOT_GITHUB_TOKEN).")

    def start_vars(self, s: Setup) -> dict[str, str]:
        return {"DEFAULT_IMAGE": DEFAULT_IMAGE}

    # --- texts ------------------------------------------------------------------

    def summary_start(self, s: Setup) -> str:
        start = self.start_name(s.endpoint)
        lines = [
            bold("Start:") + f'  cd "{s.target}" && ./{start}   {dim("(first start builds the local image)")}',
            f"  ./{start} --tui              {dim('# TUI')}",
            f"  ./{start} chat -q \"...\"       {dim('# non-interactive')}",
            f"  ./{start} cleanup-sessions   {dim('# delete unused sessions without a title')}",
            f"  ./{start} web                {dim('# Webapp in the browser (stop: ./' + start + ' stop)')}",
            f"  ./{start} --help             {dim('# all options')}",
        ]
        return "\n".join(lines)
