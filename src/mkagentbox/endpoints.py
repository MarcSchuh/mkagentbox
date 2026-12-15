"""The LLM endpoints a setup can use. Single source of truth for all agents;
agent adapters only map an endpoint onto their own config format."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Endpoint:
    slug: str        # setup folder / start script suffix, e.g. "openrouter"
    menu: str        # line in the selection menu
    name: str        # display name written into configs
    base_url: str    # OpenAI-style base URL ("" = built-in provider)
    wire: str        # "openai-compatible" | "copilot"

    @property
    def is_copilot(self) -> bool:
        return self.wire == "copilot"

    @property
    def token_env(self) -> str:
        """Env var with the bearer token in the container ("" = no token)."""
        return "" if self.is_copilot else TOKEN_ENV

    @property
    def provider_id(self) -> str:
        """Provider id in opencode.json and Hermes' providers entry."""
        return "github-copilot" if self.is_copilot else self.slug


# The variable the start scripts pass the token into the container with (by
# name), for every endpoint. The token itself is asked for (new, token) and
# stored in <setup folder>/agent.secret (mode 600, never mounted); mkagentbox
# and the start scripts never read it from the host's environment.
TOKEN_ENV = "MKAGENTBOX_LLM_TOKEN"

ENDPOINTS: tuple[Endpoint, ...] = (
    Endpoint("trustedtokens", "TrustedTokens   (OpenAI-compatible)   https://api.trustedtokens.eu/v1",
             "TrustedTokens (trustedtokens.eu)", "https://api.trustedtokens.eu/v1",
             "openai-compatible"),
    Endpoint("openrouter", "OpenRouter      (OpenAI-compatible)   https://openrouter.ai/api/v1",
             "OpenRouter (openrouter.ai)", "https://openrouter.ai/api/v1",
             "openai-compatible"),
    Endpoint("copilot", "GitHub Copilot  (device login, SSO/MFA ok, no token)",
             "GitHub Copilot (built-in, device login)", "", "copilot"),
)


def by_slug(slug: str) -> Endpoint | None:
    return next((e for e in ENDPOINTS if e.slug == slug), None)
