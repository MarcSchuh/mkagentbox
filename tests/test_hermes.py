import errno
import os
import re
import socket
import sqlite3
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest
from ruamel.yaml import YAML

from mkagentbox import files
from mkagentbox.agents import hermes


def load(target, slug):
    return YAML(typ="safe").load((target / f".mkagentbox-hermes-{slug}" / "data" / "config.yaml").read_text())


def test_trustedtokens_with_confluence(run, tmp_path):
    t = tmp_path / "h"
    r = run("new", "hermes", str(t), answers="1\ntok\n1\nexample.atlassian.net\n")
    assert r.code == 0, r.out
    c = load(t, "trustedtokens")
    assert c["model"] == {"provider": "custom:trustedtokens", "default": "aaa-model"}
    e = c["providers"]["trustedtokens"]
    assert e["transport"] == "chat_completions" and e["api_key"] == "${MKAGENTBOX_LLM_TOKEN}"
    assert e["api"] == "https://api.trustedtokens.eu/v1" and "extra_headers" not in e
    assert e["discover_models"] is False and e["models"] == ["aaa-model", "claude-opus-5", "claude-sonnet-4"]
    assert c["approvals"]["mode"] == "off" and c["security"]["protected_instruction_files"] is False
    assert c["terminal"]["cwd"] == "/workspace"
    assert "passwordless sudo" in c["agent"]["system_prompt"]
    assert "confluence-login" in c["agent"]["system_prompt"]
    m = c["mcp_servers"]["atlassian"]
    assert m["auth"] == "oauth" and m["url"].endswith("?tools=all") and "getConfluence*" in m["tools"]["include"]
    assert not (t / ".mkagentbox-hermes-trustedtokens" / "data" / ".env").exists()      # not visible to the container
    assert (t / ".mkagentbox-hermes-trustedtokens" / "agent.secret").exists()
    dockerfile = (t / ".mkagentbox-hermes-trustedtokens" / "Dockerfile").read_text()
    assert "sudo" in dockerfile
    # The browser server's Webapp settings (Hermes' managed config layer), as YAML.
    webapp = re.search(r"printf '(.*?)' > /opt/mkagentbox/webapp/config.yaml", dockerfile).group(1)
    assert YAML(typ="safe").load(webapp.replace("\\n", "\n")) == {
        "webapp": {"enabled": True, "host": "0.0.0.0", "port": 9120}}  # noqa: S104 - expected config value, not a bind
    assert "webapp" not in c


def test_update_keeps_user_settings_and_removes_confluence(run, tmp_path):
    t = tmp_path / "h"
    run("new", "hermes", str(t), answers="2\nk\n1\nexample.atlassian.net\n")
    path = t / ".mkagentbox-hermes-openrouter" / "data" / "config.yaml"
    text = path.read_text().replace("approvals:\n  mode: \"off\"", "approvals:\n  mode: smart  # mine")
    text += "display:\n  skin: dark  # keep me\nmcp_servers_extra: 1\n"
    path.write_text(text.replace("model:\n", "model:\n  # chosen in the wizard\n", 1))
    assert run("atlassian", str(t), answers="none\n").code == 0
    out = path.read_text()
    assert "mode: smart  # mine" in out and "skin: dark  # keep me" in out and "# chosen in the wizard" in out
    c = load(t, "openrouter")
    assert "mcp_servers" not in c and "Confluence" not in c["agent"]["system_prompt"]
    snapshot = path.read_text()
    assert run("update", str(t)).code == 0 and path.read_text() == snapshot


def test_terminal_cwd_and_prompt_are_reapplied(run, tmp_path):
    t = tmp_path / "h"
    run("new", "hermes", str(t), answers="2\nk\n1\n\n")
    path = t / ".mkagentbox-hermes-openrouter" / "data" / "config.yaml"
    # Simulates Hermes rewriting the file in its own style.
    path.write_text("model:\n  provider: custom:openrouter\n  default: aaa-model\n"
                    "agent:\n  max_turns: 90\n  system_prompt: ''\nterminal:\n  backend: local\n  cwd: .\n")
    assert run("update", str(t)).code == 0
    c = load(t, "openrouter")
    assert c["terminal"]["cwd"] == "/workspace" and c["agent"]["max_turns"] == 90
    assert "passwordless sudo" in c["agent"]["system_prompt"] and c["approvals"]["mode"] == "off"
    assert c["providers"]["openrouter"]["models"] == ["aaa-model", "claude-opus-5", "claude-sonnet-4"]


def test_copilot(run, net, tmp_path):
    t = tmp_path / "hc"
    r = run("new", "hermes", str(t), answers="3\n2\n\n")
    assert r.code == 0, r.out
    c = load(t, "copilot")
    assert c["model"] == {"provider": "copilot", "default": "gpt-5.4"} and "providers" not in c
    assert 'PROVIDER_SLUG="copilot"' in (t / "start-hermes-copilot.sh").read_text()
    assert not (t / ".mkagentbox-hermes-copilot" / "data" / ".env").exists()
    net.catalog = Exception("offline")
    r = run("new", "hermes", str(tmp_path / "hc2"), answers="3\nmy-model.1\n\n")
    assert r.code == 0 and load(tmp_path / "hc2", "copilot")["model"]["default"] == "my-model.1"
    r = run("new", "hermes", str(tmp_path / "hc3"), answers="3\nbad id;\n\n")
    assert r.code == 1 and "No valid model id entered" in r.out
    r = run("refresh", str(t / "start-hermes-copilot.sh"))
    assert r.code == 0 and "nothing to refresh" in r.out


def test_refresh_asks_for_a_missing_token_and_ignores_data_dotenv(run, net, tmp_path):
    t = tmp_path / "h"
    run("new", "hermes", str(t), answers="2\nk\n1\n\n")
    secret = t / ".mkagentbox-hermes-openrouter" / "agent.secret"
    secret.unlink()
    env = t / ".mkagentbox-hermes-openrouter" / "data" / ".env"
    env.write_text('MKAGENTBOX_LLM_TOKEN=x\nCOPILOT_GITHUB_TOKEN="gh"\n')
    r = run("refresh", str(t / "start-hermes-openrouter.sh"))   # data/.env is not read
    assert r.code == 1 and "No token stored" in r.out
    net.models = {"data": [{"id": "aaa-model"}, {"id": "new/one"}]}
    r = run("refresh", str(t / "start-hermes-openrouter.sh"), answers="asked\n\n")
    assert r.code == 0 and "+ new/one" in r.out
    assert net.requests[-1][1]["Authorization"] == "Bearer asked"
    assert secret.read_text() == "asked\n" and stat.S_IMODE(secret.stat().st_mode) == 0o600
    assert env.read_text() == 'MKAGENTBOX_LLM_TOKEN=x\nCOPILOT_GITHUB_TOKEN="gh"\n'      # left alone
    assert load(t, "openrouter")["providers"]["openrouter"]["models"] == ["aaa-model", "new/one"]


def test_symlinks_from_the_container_are_refused(run, tmp_path):
    # data/ is writable from inside the container; update must not follow links out of it.
    t = tmp_path / "h"
    run("new", "hermes", str(t), answers="2\nk\n1\n\n")
    data = t / ".mkagentbox-hermes-openrouter" / "data"
    victim = tmp_path / "victim.yaml"
    victim.write_text("model:\n  default: host-file\n")
    (data / "config.yaml").unlink()
    (data / "config.yaml").symlink_to(victim)
    r = run("update", str(t))
    assert r.code == 1 and "symlink" in r.out and "Traceback" not in r.out
    assert victim.read_text() == "model:\n  default: host-file\n"

    (data / "config.yaml").unlink()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    data.rename(tmp_path / "old-data")
    data.symlink_to(elsewhere)
    assert run("update", str(t)).code == 1
    assert list(elsewhere.iterdir()) == []


def test_a_symlink_swapped_in_after_the_check_is_not_followed(run, tmp_path, monkeypatch):
    # The container runs on (browser mode) while autoupdate reads data/ on the host.
    t = tmp_path / "h"
    run("new", "hermes", str(t), answers="2\nk\n1\n\n")
    victim = tmp_path / "victim"
    victim.write_text("model:\n  default: host-file\n")
    check_inside = hermes.check_inside

    def check_then_swap(path, root):
        checked = check_inside(path, root)
        if path.name == "config.yaml":
            path.unlink(missing_ok=True)
            path.symlink_to(victim)
        return checked

    monkeypatch.setattr(hermes, "check_inside", check_then_swap)
    r = run("update", str(t))
    assert r.code == 1 and "symlink" in r.out and "Traceback" not in r.out
    assert "host-file" not in r.out and "host-file" not in (t / "start-hermes-openrouter.sh").read_text()


def test_data_files_that_are_not_regular_files_are_refused(run, tmp_path):
    t = tmp_path / "h"
    run("new", "hermes", str(t), answers="2\nk\n1\n\n")
    config = t / ".mkagentbox-hermes-openrouter" / "data" / "config.yaml"
    config.unlink()
    os.mkfifo(config)                                  # would block a plain read
    r = run("update", str(t))
    assert r.code == 1 and "not a regular file" in r.out and "Traceback" not in r.out


def test_a_symlink_swapped_in_while_it_is_checked_gives_an_error_message(run, tmp_path, monkeypatch):
    # Python 3.11/3.12 resolve(): lstat sees the symlink, readlink then fails with
    # EINVAL because the container has swapped a regular file back (race probe).
    t = tmp_path / "h"
    run("new", "hermes", str(t), answers="2\nk\n1\n\n")
    config = t / ".mkagentbox-hermes-openrouter" / "data" / "config.yaml"
    config.unlink()
    config.symlink_to(tmp_path / "victim")
    is_symlink, readlink = Path.is_symlink, os.readlink
    # The link is swapped in right after the check, and out again before realpath reads it.
    monkeypatch.setattr(Path, "is_symlink", lambda p: False if p == config else is_symlink(p))

    def swapped_back(path, *args, **kwargs):
        if Path(path) == config:
            raise OSError(errno.EINVAL, os.strerror(errno.EINVAL), str(path))
        return readlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "readlink", swapped_back)
    r = run("update", str(t))
    assert r.code == 1 and "is a symlink" in r.out


@pytest.mark.parametrize("swapped_in", ["symlink", "folder"])
def test_a_file_swapped_in_before_the_write_gives_an_error_message(run, tmp_path, monkeypatch, swapped_in):
    t = tmp_path / "h"
    run("new", "hermes", str(t), answers="2\nk\n1\n\n")
    config = t / ".mkagentbox-hermes-openrouter" / "data" / "config.yaml"
    config.write_text(config.read_text().replace('cwd: "/workspace"', "cwd: ."))   # update writes it
    victim = tmp_path / "victim"
    victim.write_text("host file\n")
    read_text = files.read_text

    def read_then_swap(path):
        text = read_text(path)
        if path == config:
            config.unlink()
            if swapped_in == "symlink":
                config.symlink_to(victim)
            else:
                config.mkdir()
        return text

    monkeypatch.setattr(files, "read_text", read_then_swap)
    r = run("update", str(t))
    assert r.code == 1 and ("is a symlink" if swapped_in == "symlink" else "not a regular file") in r.out
    assert victim.read_text() == "host file\n"


def test_a_socket_in_data_is_refused(run, tmp_path, monkeypatch):
    t = tmp_path / "h"
    run("new", "hermes", str(t), answers="2\nk\n1\n\n")
    data = t / ".mkagentbox-hermes-openrouter" / "data"
    (data / "config.yaml").unlink()
    monkeypatch.chdir(data)                 # a socket path must be short
    with socket.socket(socket.AF_UNIX) as sock:
        sock.bind("config.yaml")
        monkeypatch.chdir(tmp_path)
        r = run("update", str(t))
    assert r.code == 1 and "not a regular file" in r.out


def test_setup_folder_and_data_are_private(run, tmp_path):
    old_umask = os.umask(0o022)
    try:
        t = tmp_path / "h"
        run("new", "hermes", str(t), answers="2\nk\n1\n\n")
        setup = t / ".mkagentbox-hermes-openrouter"
        workspace = t / "agent-space"
        mode = lambda p: stat.S_IMODE(p.stat().st_mode)
        assert mode(setup) == 0o700 and mode(setup / "data") == 0o700
        # Setups from before 6.3.4: update and refresh restrict them. agent-space/
        # is left alone (OpenCode's files there are root's, AD-1).
        workspace.chmod(0o777)
        for command, answers in (("update", ""), ("refresh", "\n")):
            setup.chmod(0o755)
            (setup / "data").chmod(0o755)
            assert run(command, str(t), answers=answers).code == 0
            assert mode(setup) == 0o700 and mode(setup / "data") == 0o700
            assert mode(workspace) == 0o777
    finally:
        os.umask(old_umask)


def test_a_default_model_with_escape_sequences_is_not_printed(run, tmp_path):
    # config.yaml is writable from inside the container; its default model is printed on update.
    t = tmp_path / "h"
    run("new", "hermes", str(t), answers="2\nk\n1\n\n")
    config = t / ".mkagentbox-hermes-openrouter" / "data" / "config.yaml"
    text = config.read_text()
    assert 'default: "aaa-model"' in text
    config.write_text(text.replace('default: "aaa-model"', r'default: "\e]0;owned\aevil\e[2J"', 1))
    for command, answers in (("refresh", "\n"), ("update", "")):
        r = run(command, str(t), answers=answers)
        assert r.code == 0 and "\x1b" not in r.out and "\x07" not in r.out
        assert "not a valid model id – ignored: ?]0;owned?evil?[2J" in r.out
        assert load(t, "openrouter")["model"]["default"] == "aaa-model"      # setup.json's default wins
        config.write_text(text.replace('default: "aaa-model"', r'default: "\e]0;owned\aevil\e[2J"', 1))


CLEANUP = Path(__file__).resolve().parent.parent / "src" / "mkagentbox" / "templates" / "hermes" / "cleanup-sessions.py"


def test_cleanup_sessions_deletes_only_unused_untitled_sessions(tmp_path):
    home, bin_ = tmp_path / "data", tmp_path / "bin"
    home.mkdir()
    bin_.mkdir()
    (bin_ / "hermes").write_text(f'#!/bin/sh\necho "$*" >> {tmp_path}/hermes.log\n')
    (bin_ / "hermes").chmod(0o755)
    now, h = time.time(), 3600
    db = sqlite3.connect(home / "state.db")
    db.executescript("""
        CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT, parent_session_id TEXT, started_at REAL NOT NULL,
                               ended_at REAL, last_activity_at REAL, pinned INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT);
    """)
    db.executemany("INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?)", [
        ("empty-old", None, None, now - 50 * h, None, None, 0),        # deleted
        ("blank-title", "  ", None, now - 5 * h, now - 4 * h, None, 0),  # deleted
        ("empty-young", None, None, now - 5 * h, None, now - 1 * h, 0),  # recent activity
        ("titled", "Year End Freeze", None, now - 50 * h, None, None, 0),
        ("written", None, None, now - 50 * h, None, None, 0),            # has a user message
        ("pinned", None, None, now - 50 * h, None, None, 1),
        ("parent", None, None, now - 50 * h, None, None, 0),             # has a child
        ("child", "Child", "parent", now - 50 * h, None, None, 0),
    ])
    db.executemany("INSERT INTO messages (session_id, role) VALUES (?, ?)",
                   [("written", "user"), ("empty-old", "system"), ("child", "user")])
    db.commit()
    db.close()
    env = {**os.environ, "HERMES_HOME": str(home), "PATH": f"{bin_}:{os.environ['PATH']}"}

    def cleanup(*args):
        return subprocess.run([sys.executable, str(CLEANUP), *args], env=env, capture_output=True, text=True,  # noqa: S603 - runs the script under test, no shell
                              check=False)

    r = cleanup("--dry-run")
    assert r.returncode == 0 and "2 unused session(s)" in r.stdout and "Dry run" in r.stdout
    assert not (tmp_path / "hermes.log").exists()
    r = cleanup()
    assert r.returncode == 0 and "Deleted 2 session(s)." in r.stdout, r.stdout + r.stderr
    assert (tmp_path / "hermes.log").read_text().splitlines() == [
        "sessions delete empty-old --yes", "sessions delete blank-title --yes"]
    assert "empty-young" in cleanup("--older-than", "30m", "--dry-run").stdout
    assert cleanup("--older-than", "soon").returncode == 2
    assert "No sessions yet" in subprocess.run([sys.executable, str(CLEANUP)], capture_output=True, text=True, check=False,  # noqa: S603 - runs the script under test, no shell
                                               env={**env, "HERMES_HOME": str(tmp_path / "nothing")}).stdout


def test_setup_ships_cleanup_sessions(run, tmp_path):
    t = tmp_path / "h"
    assert run("new", "hermes", str(t), answers="3\n1\n\n").code == 0
    assert (t / ".mkagentbox-hermes-copilot" / "cleanup-sessions.py").read_text() == CLEANUP.read_text()


def test_broken_config_yaml_is_reported_not_overwritten(run, tmp_path):
    t = tmp_path / "h"
    assert run("new", "hermes", str(t), answers="2\nk\n1\n\n").code == 0
    cfg = next(t.glob(".mkagentbox-hermes-*/data/config.yaml"))
    cfg.write_text("model: [unclosed\n")
    r = run("update", str(t))
    assert r.code == 1 and "config.yaml is not valid YAML" in r.out
    assert cfg.read_text() == "model: [unclosed\n"
