"""models.http_get against local HTTP servers (no fake network here)."""

import http.server
import json
import os
import subprocess
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from mkagentbox import models
from mkagentbox.ui import Abort


@contextmanager
def server(handle) -> Iterator[tuple[int, list[dict[str, str]]]]:
    """A local HTTP server; handle(handler) answers GET. Yields (port, headers of each request)."""
    seen: list[dict[str, str]] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append(dict(self.headers))
            handle(self)

        def log_message(self, *args) -> None:
            pass

    httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd.server_address[1], seen
    finally:
        httpd.shutdown()
        httpd.server_close()


def answer_json(h) -> None:
    body = json.dumps({"data": [{"id": "m"}]}).encode()
    h.send_response(200)
    h.send_header("Content-Type", "application/json")
    h.send_header("Content-Length", str(len(body)))
    h.end_headers()
    h.wfile.write(body)


def redirect_to(location: str):
    def handle(h) -> None:
        h.send_response(302)
        h.send_header("Location", location)
        h.send_header("Content-Length", "0")
        h.end_headers()
    return handle


def test_the_token_does_not_follow_a_redirect_to_another_port():
    with server(answer_json) as (other, other_seen), \
         server(redirect_to(f"http://127.0.0.1:{other}/models")) as (port, seen):
        with pytest.raises(Abort, match="not sending the token"):
            models.http_get(f"http://127.0.0.1:{port}/models", {"Authorization": "Bearer secret-token"}, 5)
        assert seen and seen[0].get("Authorization") == "Bearer secret-token"
        assert not other_seen                       # the second port never got a request


def test_the_token_does_not_follow_a_redirect_to_another_host():
    with server(answer_json) as (other, other_seen), \
         server(redirect_to(f"http://localhost:{other}/models")) as (port, _):
        with pytest.raises(Abort):
            models.http_get(f"http://127.0.0.1:{port}/models", {"Authorization": "Bearer t"}, 5)
        assert not other_seen


def test_https_to_http_is_another_origin():
    assert models._origin("https://h.example/v1") != models._origin("http://h.example:443/v1")
    assert models._origin("https://H.example:443/a") == models._origin("https://h.example/b")
    assert models._origin("http://h.example/a") == models._origin("http://h.example:80/b")


def test_redirects_within_the_origin_and_without_a_token_are_followed():
    def same(h) -> None:
        if h.path == "/old":
            redirect_to("/models")(h)
        else:
            answer_json(h)
    with server(same) as (port, seen):
        assert models.http_get(f"http://127.0.0.1:{port}/old", {"Authorization": "Bearer t"}, 5) == {"data": [{"id": "m"}]}
        assert [s.get("Authorization") for s in seen] == ["Bearer t", "Bearer t"]
    with server(answer_json) as (other, other_seen), \
         server(redirect_to(f"http://127.0.0.1:{other}/api.json")) as (port, _):
        assert models.http_get(f"http://127.0.0.1:{port}/api.json", None, 5) == {"data": [{"id": "m"}]}
        assert other_seen and "Authorization" not in other_seen[0]


def test_the_catalog_url_is_not_read_from_the_environment():
    code = "from mkagentbox import models; print(models.MODELS_DEV_URL)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,  # noqa: S603 - this interpreter, no shell
                         env={**os.environ, "MODELS_DEV_URL": "http://127.0.0.1:1/evil.json"}).stdout.strip()
    assert out == "https://models.dev/api.json"
