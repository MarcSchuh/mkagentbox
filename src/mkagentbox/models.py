"""Model discovery: an endpoint's GET /models, or the public models.dev catalog
for GitHub Copilot (lists Copilot model ids without a login)."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from mkagentbox.endpoints import Endpoint
from mkagentbox.ui import Abort

MODELS_DEV_URL = "https://models.dev/api.json"
# Model ids end up in shell, JSON and YAML; anything else is dropped.
VALID_ID = re.compile(r"^[A-Za-z0-9._/:+-]+$")


class FetchError(Exception):
    pass


def _origin(url: str) -> tuple[str, str, int | None]:
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    return scheme, (parts.hostname or "").lower(), parts.port or {"https": 443, "http": 80}.get(scheme)


class _TokenRedirects(urllib.request.HTTPRedirectHandler):
    """urllib copies the Authorization header to the redirect target. With a
    token, only redirects within the same origin (scheme, host, port) are
    followed, so https never turns into http either."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.has_header("Authorization") and _origin(newurl) != _origin(req.full_url):
            raise Abort(f"{req.full_url} redirects to {newurl} – not sending the token there. "
                        "Check the endpoint's address.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def http_get(url: str, headers: dict[str, str] | None = None, timeout: float = 30) -> object:
    """GET url and parse JSON. Tests replace this function."""
    req = urllib.request.Request(url, headers={"User-Agent": "mkagentbox", **(headers or {})})  # noqa: S310 - https URLs (endpoint table, models.dev)
    try:
        with urllib.request.build_opener(_TokenRedirects()).open(req, timeout=timeout) as resp:
            return json.load(resp)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise FetchError(str(exc)) from exc


def _clean(ids) -> list[str]:
    return sorted({i for i in ids if isinstance(i, str) and VALID_ID.match(i)})


def endpoint_models(endpoint: Endpoint, token: str, timeout: float = 30) -> list[str]:
    """Text models of an OpenAI-style /models response ({"data": [...]} or a bare
    list). Embedding models (output_modalities without "text") are dropped."""
    data = http_get(f"{endpoint.base_url}/models", {"Authorization": f"Bearer {token}"}, timeout)
    items = data.get("data", data) if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise FetchError("unexpected response format")
    ids = []
    for item in items:
        if not isinstance(item, dict):
            continue
        outputs = (item.get("architecture") or {}).get("output_modalities") or ["text"]
        if "text" in outputs:
            ids.append(item.get("id"))
    return _clean(ids)


def copilot_models() -> list[str]:
    """Copilot text models with tool calling from models.dev; [] if unreachable.
    Which of them a seat may use is decided by the Copilot plan/org policy."""
    try:
        data = http_get(MODELS_DEV_URL)
    except FetchError:
        return []
    if not isinstance(data, dict):
        return []
    models = (data.get("github-copilot") or {}).get("models") or {}
    ids = []
    for model in models.values():
        if not isinstance(model, dict) or model.get("tool_call") is not True:
            continue
        if "text" not in ((model.get("modalities") or {}).get("output") or ["text"]):
            continue
        if model.get("status") == "deprecated":
            continue
        ids.append(model.get("id"))
    return _clean(ids)
