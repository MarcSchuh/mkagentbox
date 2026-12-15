"""What every agent adapter provides. The CLI drives the flow; an adapter only
knows its own file layout and config format."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from mkagentbox import VERSION, confluence, models, state
from mkagentbox.endpoints import Endpoint
from mkagentbox.files import (
    header_vars,
    private_dir,
    read_header_var,
    render,
    template,
    write_secret,
    write_text,
)
from mkagentbox.state import Setup
from mkagentbox.ui import Abort, bold, dim, ok, printable, warn

SECRET_FILE = "agent.secret"  # noqa: S105 - a file name, not a secret


class Agent(ABC):
    name: str                  # "opencode" | "hermes"
    title: str                 # "OpenCode"
    supports_confluence = False

    @property
    def setup_prefix(self) -> str:
        """.mkagentbox-<agent>- -> .mkagentbox-opencode-<slug>/"""
        return f".mkagentbox-{self.name}-"

    @property
    def start_prefix(self) -> str:
        """start-<agent>- -> start-opencode-<slug>.sh"""
        return f"start-{self.name}-"

    # --- names ------------------------------------------------------------------
    def setup_dirname(self, endpoint: Endpoint) -> str:
        return f"{self.setup_prefix}{endpoint.slug}"

    def start_name(self, endpoint: Endpoint) -> str:
        return f"{self.start_prefix}{endpoint.slug}.sh"

    def setup_dir(self, s: Setup) -> Path:
        return s.target / self.setup_dirname(s.endpoint)

    def start_script(self, s: Setup) -> Path:
        return s.target / self.start_name(s.endpoint)

    def owns_start_name(self, name: str) -> bool:
        """True if name looks like a start script of this agent."""
        return name.endswith(".sh") and name.startswith(self.start_prefix)

    def setup_slug(self, dirname: str) -> str | None:
        """Endpoint slug of a setup folder name."""
        p = self.setup_prefix
        return dirname[len(p):] if dirname.startswith(p) and len(dirname) > len(p) else None

    def owns_setup_dirname(self, dirname: str) -> bool:
        return self.setup_slug(dirname) is not None

    def is_generated(self, script: Path) -> bool:
        """True if script is a start script generated for this agent (name and
        SETUP_DIRNAME header); foreign start-*.sh files are not."""
        dirname = read_header_var(script, "SETUP_DIRNAME") if script.is_file() else None
        return self.owns_start_name(script.name) and dirname is not None and self.owns_setup_dirname(dirname)

    def gitignore_names(self, s: Setup) -> list[str]:
        return [f"{state.WORKSPACE_DIRNAME}/", f"{self.setup_dirname(s.endpoint)}/", self.start_name(s.endpoint)]

    # --- tokens -----------------------------------------------------------------
    def token_required(self, endpoint: Endpoint) -> bool:
        return not endpoint.is_copilot

    def secret_path(self, s: Setup) -> Path:
        """The stored endpoint token (mode 600). In the setup folder itself,
        which no container mounts."""
        return self.setup_dir(s) / SECRET_FILE

    def store_token(self, s: Setup, value: str) -> bool:
        """Store the endpoint token; True if it changed."""
        path = self.secret_path(s)
        if self.stored_token(s) == value:
            return False
        write_secret(path, value + "\n")
        return True

    def stored_token(self, s: Setup) -> str | None:
        path = self.secret_path(s)
        if path.is_symlink():
            raise Abort(f"{path} is a symlink – not reading it. Remove it and run again.")
        return (path.read_text().strip() or None) if path.is_file() else None

    # --- models -----------------------------------------------------------------
    copilot_needs_default = True   # without catalog: ask for an id (OpenCode: pick in the TUI)

    @abstractmethod
    def current_default(self, s: Setup) -> str | None:
        """Default model as currently set in the agent's config (the user may
        have switched it there); checked with checked_model."""

    def checked_model(self, s: Setup, model: str) -> str | None:
        """A model id read from the agent's config, None if it is empty or not
        a valid model id (models.VALID_ID, like the endpoint's ids). The config
        may be written from inside the container (Hermes' data/config.yaml):
        such a value must not reach a terminal (escape sequences) or the files
        mkagentbox generates."""
        if model and not models.VALID_ID.match(model):
            warn(f"{self.setup_dirname(s.endpoint)}: the {self.title} config names a default model that is not a "
                 f"valid model id – ignored: {printable(model)}")
            return None
        return model or None

    # --- files ------------------------------------------------------------------
    def private_dirs(self, s: Setup) -> list[Path]:
        """Folders only you may enter (mode 700): the setup folder (token,
        config). Never agent-space/: files the OpenCode container creates there
        belong to root (AD-1 in AGENTS.md)."""
        return [self.setup_dir(s)]

    def make_private_dirs(self, s: Setup) -> None:
        """Create the private folders, or restrict existing ones (setups from
        before 6.3.4 got the umask's mode)."""
        for d in self.private_dirs(s):
            private_dir(d)

    @abstractmethod
    def write_config(self, s: Setup) -> None:
        """Create or merge the agent's config (managed keys only). Calls
        make_private_dirs first."""

    @abstractmethod
    def write_runtime(self, s: Setup) -> None:
        """Dockerfile and other generated files in the setup folder."""

    def write_all(self, s: Setup) -> None:
        self.make_private_dirs(s)
        s.workspace.mkdir(parents=True, exist_ok=True)
        self.write_config(s)
        self.write_runtime(s)
        write_text(self.start_script(s), self.render_start(s), executable=True)
        ok(f"written: {self.start_name(s.endpoint)}")
        state.save(s, self.setup_dir(s))
        ok(f"written: {self.setup_dirname(s.endpoint)}/setup.json")

    # --- loading ----------------------------------------------------------------
    def load(self, script: Path) -> Setup:
        """Read a setup: its start script and <setup folder>/setup.json."""
        if not script.is_file():
            raise Abort(f"Start script not found: {script}")
        dirname = read_header_var(script, "SETUP_DIRNAME")
        if not dirname or not self.owns_setup_dirname(dirname):
            raise Abort(f"{script} does not look like a generated {self.title} start script.")
        target = script.parent.absolute()
        setup_dir = target / dirname
        if not setup_dir.is_dir():
            raise Abort(f"{dirname}/ is missing next to {script.name} – nothing to update from.")
        s = state.load_json(self.name, target, setup_dir)
        if s is None:
            raise Abort(f"{dirname}/{state.STATE_FILE} is missing – create the setup again: "
                        f"mkagentbox new {self.name} {target}")
        current = self.current_default(s)
        if current:
            s.default_model = current
        return s

    # --- start script -----------------------------------------------------------
    @abstractmethod
    def copilot_help(self, s: Setup) -> str:
        """Comment block for the start script's --help: the Copilot login."""

    def start_vars(self, s: Setup) -> dict[str, str]:
        """Agent-specific header variables (also usable as @@NAME@@)."""
        return {}

    def render_start(self, s: Setup) -> str:
        e = s.endpoint
        if e.is_copilot:
            auth = self.copilot_help(s)
        else:
            auth = (f"# Token ({e.name}): stored in {self.setup_dirname(e)}/{SECRET_FILE} (mode 600,\n"
                    "# not mounted). A new token: mkagentbox token <this file>")
        extra = self.start_vars(s)
        return render(f"{self.name}/start.sh", {
            **extra,
            "PROVIDER_NAME": e.name,
            "START": self.start_name(e),
            "SETUP_DIRNAME": self.setup_dirname(e),
            "AUTH_HELP": auth,
            "CONFLUENCE_HELP": self.confluence_help(s),
            "PREAMBLE": template("common/preamble.sh").rstrip("\n"),
            "TOKEN": template("common/token.sh").rstrip("\n"),
            "WEB": template("common/web.sh").rstrip("\n"),
            "HEADER_VARS": header_vars({
                "GENERATOR_VERSION": VERSION,
                "PROVIDER_SLUG": e.slug,
                "SETUP_DIRNAME": self.setup_dirname(e),
                "CONFLUENCE_SITE": s.confluence_site,
                **extra,
            }).rstrip("\n"),
        })

    # --- texts ------------------------------------------------------------------
    def confluence_help(self, s: Setup) -> str:
        """Comment block for the start script's --help."""
        if s.confluence_site:
            return (f"# Atlassian (Confluence + Jira): {s.confluence_site}, via Atlassian's MCP server.\n"
                    "#   The write tools are hidden from the agent: that prevents accidental writes,\n"
                    "#   not those of a misled agent (the login itself can write).\n"
                    f"#   ./{self.start_name(s.endpoint)} confluence-login   log in (SSO/2FA in your browser);\n"
                    "#   once, and again when the login has expired.")
        if self.supports_confluence:
            return ("# Atlassian (Confluence + Jira): not connected. Add it with:\n"
                    "#   mkagentbox atlassian <this file>")
        return ""

    def confluence_prompt(self, s: Setup) -> str:
        return confluence.prompt_hint(s.confluence_site, self.start_name(s.endpoint)) if s.confluence_site else ""

    copilot_login_choice: str   # step 2 of the Copilot login, e.g. "(choose GitHub.com)"
    copilot_login_note: str     # footnote

    def summary_login(self, s: Setup) -> str:
        """Login steps needed before the first start ("" if none)."""
        if not s.endpoint.is_copilot:
            return ""
        return "\n".join([
            bold("FIRST: GitHub Copilot login (once per project, device flow):"),
            "  1. With SAML SSO: open https://github.com/orgs/<ORG>/sso first (active SSO session).",
            f"  2. ./{self.start_name(s.endpoint)} copilot-login   {self.copilot_login_choice}",
            "  3. Enter the code shown at https://github.com/login/device.",
            dim(f"  Needs a Copilot Business/Enterprise seat. {self.copilot_login_note}"),
        ])

    @abstractmethod
    def summary_start(self, s: Setup) -> str:
        """How to start the agent."""
