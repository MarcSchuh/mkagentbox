"""Shared fixtures. The generator runs in-process (cli.main) with a fake network
(models.http_get); generated start scripts run as real bash processes with a
docker stub in PATH. No network, no docker, no real token needed."""

from __future__ import annotations

import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mkagentbox import cli, models

TOKEN_VARS = ("MKAGENTBOX_LLM_TOKEN", "OPENROUTER_API_KEY", "TRUSTEDTOKENS_API_KEY", "COPILOT_GITHUB_TOKEN",
              "CONFLUENCE_SITE", "OPENCODE_VERSION", "HERMES_IMAGE")

DEFAULT_MODELS = {"data": [{"id": "claude-opus-5"}, {"id": "claude-sonnet-4"}, {"id": "aaa-model"}]}
CATALOG = {"github-copilot": {"models": {
    "gpt-5.4": {"id": "gpt-5.4", "tool_call": True, "modalities": {"output": ["text"]}},
    "claude-sonnet-5": {"id": "claude-sonnet-5", "tool_call": True, "modalities": {"output": ["text"]}},
    "no-tools": {"id": "no-tools", "tool_call": False},
    "old-model": {"id": "old-model", "tool_call": True, "status": "deprecated"},
    "embed-1": {"id": "embed-1", "tool_call": True, "modalities": {"output": ["embeddings"]}},
}}, "openai": {"models": {"gpt-x": {"id": "gpt-x", "tool_call": True}}}}


class FakeNet:
    """Replaces models.http_get. Set .models / .catalog to a payload, or to an
    Exception instance to simulate a failure. .requests records (url, headers)."""

    def __init__(self) -> None:
        self.models: object = DEFAULT_MODELS
        self.catalog: object = CATALOG
        self.requests: list[tuple[str, dict]] = []

    def __call__(self, url: str, headers: dict | None = None, timeout: float = 30) -> object:
        self.requests.append((url, dict(headers or {})))
        payload = self.catalog if "models.dev" in url else self.models
        if isinstance(payload, Exception):
            raise models.FetchError(str(payload))
        return payload


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for var in TOKEN_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")


@pytest.fixture
def net(monkeypatch) -> FakeNet:
    fake = FakeNet()
    monkeypatch.setattr(models, "http_get", fake)
    return fake


class Result:
    def __init__(self, code: int, out: str) -> None:
        self.code, self.out = code, out


@pytest.fixture
def run(monkeypatch, capsys, net):
    """run(*argv, answers="", **env) -> Result(code, stdout+stderr)."""

    def _run(*argv: str, answers: str = "", **env: str) -> Result:
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        monkeypatch.setattr(sys, "stdin", io.StringIO(answers))
        code = cli.main(list(argv))
        captured = capsys.readouterr()
        for key in env:
            monkeypatch.delenv(key, raising=False)
        return Result(code, captured.out + captured.err)

    return _run


DOCKER_STUB = r"""#!/usr/bin/env bash
# Fake docker: logs every call; keeps a fake image store (one tag per line)
# and a list of existing volumes.
printf '%s\n' "$*" >> "$DOCKER_LOG"
# What docker run would pass in (the token travels by name, -e NAME).
[ "$1" = run ] && printf '%s\n' "${MKAGENTBOX_LLM_TOKEN:-}" > "$DOCKER_LOG.token"
[ "$1" = run ] && printf '%s\n' "${OPENROUTER_API_KEY:-}" > "$DOCKER_LOG.openrouter"
touch "$DOCKER_IMAGES" "$DOCKER_VOLUMES"
forget() { grep -vxF -- "$1" "$DOCKER_LOG.$2" > "$DOCKER_LOG.tmp" 2>/dev/null; mv "$DOCKER_LOG.tmp" "$DOCKER_LOG.$2"; }
last="${!#}"
case "$1 ${2:-}" in
  "volume inspect") grep -qxF -- "$last" "$DOCKER_VOLUMES" || exit 1; echo "[]" ;;
  "image inspect") grep -qxF -- "$last" "$DOCKER_IMAGES" || exit 1; echo "sha256:$last" ;;
  "image ls") prefix="${last%\*}"; grep -F -- "$prefix" "$DOCKER_IMAGES" | tac ;;
  "image rm") shift 2; for t in "$@"; do grep -vxF -- "$t" "$DOCKER_IMAGES" > "$DOCKER_IMAGES.tmp"; mv "$DOCKER_IMAGES.tmp" "$DOCKER_IMAGES"; done ;;
  # Browser server containers: names in $DOCKER_LOG.running / .stopped.
  "container inspect") state=""
    grep -qxF -- "$last" "$DOCKER_LOG.running" 2>/dev/null && state=true
    grep -qxF -- "$last" "$DOCKER_LOG.stopped" 2>/dev/null && state=false
    [ -n "$state" ] || exit 1
    case "$*" in
      *State.Running*) echo "$state" ;;
      *RestartPolicy*) cat "$DOCKER_LOG.policy" 2>/dev/null || echo no ;;
      *PortBindings*) cat "$DOCKER_LOG.binding" ;;
      *) echo "[]" ;;
    esac ;;
  "update --restart") printf '%s\n' "$3" > "$DOCKER_LOG.policy" ;;
  "stop -t") grep -qxF -- "$last" "$DOCKER_LOG.running" 2>/dev/null && printf '%s\n' "$last" >> "$DOCKER_LOG.stopped"
    forget "$last" running ;;
  "rm -f") forget "$last" running; forget "$last" stopped; rm -f "$DOCKER_LOG.policy" ;;
  "port "*) grep -qxF -- "$2" "$DOCKER_LOG.running" 2>/dev/null || exit 1; cat "$DOCKER_LOG.port"
    # STUB_WEB_CRASH_LATER: the server ends after docker published its port.
    if [ -n "${STUB_WEB_CRASH_LATER:-}" ]; then forget "$2" running; printf '%s\n' "$2" >> "$DOCKER_LOG.stopped"; fi ;;
  "logs --tail") echo "stub server log" ;;
  "run -p")   # web: run -p <publish> -d --name <name> ...
    [ -n "${STUB_RUN_FAIL:-}" ] && { echo "docker: invalid mount config" >&2; exit 125; }
    if [ -n "${STUB_PORT_TAKEN:-}" ] && [ "$3" = "127.0.0.1:$STUB_PORT_TAKEN:${3##*:}" ]; then
      echo "Bind for $3 failed: port is already allocated" >&2; exit 125
    fi
    port="${3#127.0.0.1:}"; port="${port%%:*}"
    printf '%s\n' "$port" > "$DOCKER_LOG.binding"   # the host port asked for ("": docker picks)
    printf '127.0.0.1:%s\n' "${port:-${STUB_FREE_PORT:-41001}}" > "$DOCKER_LOG.port"
    if [ -n "${STUB_WEB_CRASH:-}" ]; then printf '%s\n' "$6" >> "$DOCKER_LOG.stopped"
    else printf '%s\n' "$6" >> "$DOCKER_LOG.running"; fi
    env | grep -E '^(OPENCODE_PASSWORD|HERMES_DASHBOARD_BASIC_AUTH_[A-Z]+)=' | sort > "$DOCKER_LOG.webenv"
    echo "0123abcd" ;;
  build*)
    [ -n "${STUB_BUILD_FAIL:-}" ] && { echo "network down"; exit 1; }
    while [ "$#" -gt 0 ]; do [ "$1" = "-t" ] && tag="$2"; shift; done
    grep -vxF -- "$tag" "$DOCKER_IMAGES" > "$DOCKER_IMAGES.tmp"; mv "$DOCKER_IMAGES.tmp" "$DOCKER_IMAGES"
    printf '%s\n' "$tag" >> "$DOCKER_IMAGES" ;;
esac
exit 0
"""

CURL_STUB = r"""#!/usr/bin/env bash
case "$*" in
  *registry.npmjs.org/@opencode%2Fcli/latest*) [ -n "${STUB_NPM_FAIL:-}" ] && exit 28
    printf '{"name":"@opencode/cli","version":"%s"}' "${STUB_NPM_VERSION:-2.0.0}" ;;
  *registry.npmjs.org/@opencode%2Fcli) [ -n "${STUB_NPM_FAIL:-}${STUB_NPM_DOC_FAIL:-}" ] && exit 28
    printf '%s\n' "$*" >> "$DOCKER_LOG.curl"
    # Package document: by default the latest release is old enough.
    v="${STUB_NPM_VERSION:-2.0.0}"
    if [ -n "${STUB_NPM_DOC:-}" ]; then printf '%s' "$STUB_NPM_DOC"; else
      printf '{"dist-tags":{"latest":"%s"},"versions":{"%s":{}},"time":{"%s":"2020-01-01T00:00:00.000Z"}}' "$v" "$v" "$v"
    fi ;;
  */api/pair*) cat > "$DOCKER_LOG.curlstdin"; printf '%s\n' "$*" >> "$DOCKER_LOG.curl"
    [ -n "${STUB_PAIR_FAIL:-}" ] && exit 22
    printf '{"code":"PAIRCODE","expires_in":300}' ;;
  *http://127.0.0.1:*) exit 0 ;;   # the browser server answers
  *registry.npmjs.org*) exit 22 ;;   # e.g. the old opencode-ai package: must not be asked
  *) exit 22 ;;
esac
"""


class Shell:
    """Runs generated start scripts with stubbed docker/curl (bash from PATH,
    or TEST_BASH)."""

    def __init__(self, root: Path) -> None:
        self.bin = root / "stubbin"
        self.bin.mkdir()
        for name, body in (("docker", DOCKER_STUB), ("curl", CURL_STUB)):
            (self.bin / name).write_text(body)
            (self.bin / name).chmod(0o755)
        self.log = root / "docker.log"
        self.images = root / "docker.images"
        self.volumes = root / "docker.volumes"

    @property
    def bash(self) -> str:
        # TEST_BASH=/path/to/bash-3.2 runs the scripts with macOS' bash version.
        return os.environ.get("TEST_BASH", "bash")

    def run(self, script: Path, *args: str, stdin: str = "", _direct: bool = False, **env: str) -> Result:
        """Run script with bash (or, with _direct=True, run the program itself)."""
        self.log.write_text("")
        Path(f"{self.log}.curl").write_text("")
        full_env = {k: v for k, v in os.environ.items() if k not in TOKEN_VARS}
        # Self-update off unless a test turns it on (uv run puts mkagentbox on PATH).
        full_env.update({"PATH": f"{self.bin}:{os.environ['PATH']}",
                         "MKAGENTBOX_AUTO_UPDATE": "0",
                         "DOCKER_LOG": str(self.log), "DOCKER_IMAGES": str(self.images),
                         "DOCKER_VOLUMES": str(self.volumes), **env})
        argv = [str(script), *args] if _direct else [self.bash, str(script), *args]
        res = subprocess.run(argv, input=stdin, capture_output=True, text=True, env=full_env, check=False)  # noqa: S603 - runs the script under test, no shell
        return Result(res.returncode, res.stdout + res.stderr)

    def calls(self, prefix: str = "") -> list[str]:
        return [line for line in self.log.read_text().splitlines() if line.startswith(prefix)]


@pytest.fixture
def shell(tmp_path) -> Shell:
    return Shell(tmp_path)
