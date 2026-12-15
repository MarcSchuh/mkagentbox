"""Per-setup state, kept in <setup folder>/setup.json."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from mkagentbox import VERSION
from mkagentbox.endpoints import Endpoint, by_slug
from mkagentbox.files import write_text
from mkagentbox.ui import Abort

STATE_FILE = "setup.json"
# The only project folder an agent sees (-> /workspace); shared by all setups
# in a target.
WORKSPACE_DIRNAME = "agent-space"


@dataclass
class Setup:
    agent: str                      # "opencode" | "hermes"
    target: Path                    # folder holding agent-space/ and the start script
    endpoint: Endpoint
    models: list[str] = field(default_factory=list)
    default_model: str = ""
    confluence_site: str = ""       # https://<name>.atlassian.net or ""
    previous_version: str | None = None   # generator version found on load
    models_checked: int = 0         # unix time of the last model list check (autoupdate)

    @property
    def workspace(self) -> Path:
        return self.target / WORKSPACE_DIRNAME


def save(setup: Setup, setup_dir: Path) -> None:
    data = {
        "schema": 1,
        "agent": setup.agent,
        "generator_version": VERSION,
        "endpoint": setup.endpoint.slug,
        "models": setup.models,
        "default_model": setup.default_model,
        "confluence_site": setup.confluence_site,
        "models_checked": setup.models_checked,
    }
    write_text(setup_dir / STATE_FILE, json.dumps(data, indent=2) + "\n")


def load_json(agent: str, target: Path, setup_dir: Path) -> Setup | None:
    path = setup_dir / STATE_FILE
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
    except ValueError as exc:
        raise Abort(f"{path} is not valid JSON ({exc}) – fix or delete it and create the setup again.") from exc
    endpoint = by_slug(data.get("endpoint", "")) if isinstance(data, dict) else None
    if endpoint is None or data.get("agent") != agent:
        raise Abort(f"{path} does not describe a known {agent} setup.")
    return Setup(agent, target, endpoint, list(data.get("models") or []), data.get("default_model") or "",
                 data.get("confluence_site") or "", data.get("generator_version"),
                 models_checked=int(data.get("models_checked") or 0))

