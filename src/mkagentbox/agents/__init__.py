from mkagentbox.agents.base import Agent
from mkagentbox.agents.hermes import Hermes
from mkagentbox.agents.opencode import OpenCode

AGENTS: dict[str, Agent] = {a.name: a for a in (OpenCode(), Hermes())}


def for_start_script(name: str) -> Agent | None:
    """Adapter that generated a start script, by its file name."""
    return next((a for a in AGENTS.values() if a.owns_start_name(name)), None)
