"""OpenCode (opencode.ai): own image built from node:24 + @opencode/cli
(OpenCode 2; 1.x pins use the old package opencode-ai), config opencode.json
mounted read-only, state in a per-project Docker volume. OpenCode runs as root
on purpose (installs anything without sudo; AD-1 in AGENTS.md).

opencode.json is deliberately written in the V1 shape (permission, provider,
mcp.<name>, ...): OpenCode 2 reads it unchanged (normalised in memory, see
opencode.ai/v2/docs/migrate-v1), and OpenCode 1 pins keep working."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mkagentbox import confluence
from mkagentbox.agents.base import Agent
from mkagentbox.endpoints import TOKEN_ENV
from mkagentbox.files import template, write_text
from mkagentbox.state import Setup
from mkagentbox.ui import bold, dim, ok, warn

NPM = {"openai-compatible": "@ai-sdk/openai-compatible"}

# No prompts at all: the bounded mount, not a confirmation dialog, limits the
# agent. "*" covers all tools; three special cases need their own rule:
# read (lifts the default deny for .env), external_directory (outside
# /workspace), doom_loop (no prompt on repetitions).
PERMISSION = {
    "*": "allow",
    "doom_loop": "allow",
    "read": {"*": "allow"},
    "external_directory": {"*": "allow"},
}
SCHEMA = "https://opencode.ai/config.json"

# Build context is the setup folder; only these two files belong in the image.
DOCKERIGNORE = "*\n!Dockerfile\n!entrypoint.sh\n"


class OpenCode(Agent):
    name = "opencode"
    title = "OpenCode"
    supports_confluence = True
    copilot_needs_default = False   # without catalog the model is picked in the TUI (/models)
    copilot_login_choice = "(choose GitHub.com; or /connect in the TUI)"
    copilot_login_note = "opencode.json allows only github-copilot."

    def _config_path(self, s: Setup) -> Path:
        return self.setup_dir(s) / "opencode.json"

    def _load_config(self, s: Setup) -> dict:
        path = self._config_path(s)
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text())
        except ValueError:
            data = None
        if not isinstance(data, dict):
            warn(f"{path.name} is not valid JSON – it will be overwritten.")
            return {}
        return data

    # --- models -----------------------------------------------------------------
    def current_default(self, s: Setup) -> str | None:
        model = self._load_config(s).get("model") or ""
        prefix = f"{s.endpoint.provider_id}/"
        return self.checked_model(s, model[len(prefix):]) if model.startswith(prefix) else None

    # --- opencode.json ----------------------------------------------------------
    def build_config(self, s: Setup, cfg: dict) -> dict:
        """Merge the managed keys into cfg (everything else is kept):
        $schema, model, permission, provider.<id> or the Copilot provider
        lock, mcp.atlassian; autoupdate only if absent (the start script keeps
        the image current; OpenCode's self-update would only patch the
        throwaway container – entrypoint.sh also sets
        OPENCODE_DISABLE_AUTOUPDATE, since OpenCode 2 honours the update
        setting only in the global config)."""
        e = s.endpoint
        cfg["$schema"] = SCHEMA
        if s.default_model:
            cfg["model"] = f"{e.provider_id}/{s.default_model}"
        cfg.setdefault("autoupdate", False)
        cfg["permission"] = dict(PERMISSION)
        if e.is_copilot:
            # Built-in provider, credentials from the device login. OpenCode is
            # pinned to it (only GitHub-provided LLMs allowed) – otherwise it
            # also offers e.g. OpenCode Zen and may use it for session titles.
            # enabled_providers: deprecated but honoured. Policies stay under
            # experimental: OpenCode 1 only knows them there, OpenCode 2 merges
            # them into the top-level "policies" (move them there in 7.0).
            cfg["enabled_providers"] = [e.provider_id]
            cfg.setdefault("experimental", {})["policies"] = [
                {"effect": "deny", "action": "provider.use", "resource": "*"},
                {"effect": "allow", "action": "provider.use", "resource": e.provider_id},
            ]
        else:
            options: dict[str, Any] = {"baseURL": e.base_url, "apiKey": f"{{env:{TOKEN_ENV}}}"}
            # tool_call: true – for providers unknown to models.dev OpenCode would
            # otherwise assume no tool calling and offer no bash/edit tools.
            cfg.setdefault("provider", {})[e.provider_id] = {
                "npm": NPM[e.wire],
                "name": e.name,
                "options": options,
                "models": {m: {"name": m, "tool_call": True} for m in s.models},
            }
        self._apply_confluence(s, cfg)
        return cfg

    def _apply_confluence(self, s: Setup, cfg: dict) -> None:
        """mcp.atlassian with a pinned OAuth callback port (confluence-login),
        and permission rules: deny all atlassian_* tools, then allow the read
        ones – the last matching rule wins, denied tools are hidden."""
        mcp = cfg.get("mcp") if isinstance(cfg.get("mcp"), dict) else None
        if not s.confluence_site:
            if mcp is not None:
                mcp.pop(confluence.SERVER_NAME, None)
                if not mcp:
                    del cfg["mcp"]
            return
        cfg.setdefault("mcp", {})[confluence.SERVER_NAME] = {
            "type": "remote",
            "url": confluence.MCP_URL,
            "oauth": {"callbackPort": confluence.OPENCODE_CALLBACK_PORT},
            "timeout": 30000,
        }
        cfg["permission"][f"{confluence.SERVER_NAME}_*"] = "deny"
        for tool in confluence.READ_TOOLS:
            cfg["permission"][f"{confluence.SERVER_NAME}_{tool}"] = "allow"

    def write_config(self, s: Setup) -> None:
        self.make_private_dirs(s)
        path = self._config_path(s)
        existed = path.exists()
        cfg = self.build_config(s, self._load_config(s))
        write_text(path, json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
        ok(f"{'updated' if existed else 'written'}: {self.setup_dirname(s.endpoint)}/opencode.json"
           + (" (managed keys replaced, other keys kept)" if existed else ""))

    # --- runtime files ----------------------------------------------------------
    def write_runtime(self, s: Setup) -> None:
        d = self.setup_dir(s)
        name = self.setup_dirname(s.endpoint)
        write_text(d / "Dockerfile", template("opencode/Dockerfile"))
        write_text(d / "entrypoint.sh", template("opencode/entrypoint.sh"), executable=True)
        write_text(d / ".dockerignore", DOCKERIGNORE)
        write_text(d / "confluence-login.sh", template("opencode/confluence-login.sh"))
        write_text(d / ".gitignore", "*\n")
        ok(f"written: {name}/{{Dockerfile, entrypoint.sh, .dockerignore, confluence-login.sh, .gitignore}}")

    # --- start script -----------------------------------------------------------
    def copilot_help(self, s: Setup) -> str:
        return ("# GitHub Copilot login (once per project, kept in the state volume):\n"
                f"#   ./{self.start_name(s.endpoint)} copilot-login       device flow (or /connect in the TUI); with SAML\n"
                "#   SSO open https://github.com/orgs/<ORG>/sso first. No token on the host needed.")

    def start_vars(self, s: Setup) -> dict[str, str]:
        return {"CONFLUENCE_CALLBACK_PORT": str(confluence.OPENCODE_CALLBACK_PORT)}

    # --- texts ------------------------------------------------------------------

    def summary_start(self, s: Setup) -> str:
        start = self.start_name(s.endpoint)
        lines = [
            bold("Start:") + f'  cd "{s.target}" && ./{start}',
            f"  ./{start} run \"Explain this repo\"   {dim('# non-interactive')}",
            f"  ./{start} bash                        {dim('# shell in the container')}",
            f"  ./{start} web                         {dim('# in the browser (stop: ./' + start + ' stop)')}",
            f"  ./{start} --help                      {dim('# all options')}",
        ]
        return "\n".join(lines)
