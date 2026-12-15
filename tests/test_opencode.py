import json
import os
import stat
import subprocess

import pytest

from mkagentbox import VERSION, cli


def cfg(target, slug):
    return json.loads((target / f".mkagentbox-opencode-{slug}" / "opencode.json").read_text())


def test_trustedtokens_in_git_repo(run, net, tmp_path):
    t = tmp_path / "p"
    t.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=t, check=True)  # noqa: S607 - tool from PATH
    r = run("new", "opencode", str(t), answers="1\ntok-123\n2\n\n")
    assert r.code == 0, r.out
    c = cfg(t, "trustedtokens")
    p = c["provider"]["trustedtokens"]
    assert c["model"] == "trustedtokens/claude-opus-5"           # sorted, choice 2
    assert p["npm"] == "@ai-sdk/openai-compatible"
    assert p["options"] == {"baseURL": "https://api.trustedtokens.eu/v1", "apiKey": "{env:MKAGENTBOX_LLM_TOKEN}"}
    assert all(m["tool_call"] for m in p["models"].values()) and len(p["models"]) == 3
    assert c["permission"]["*"] == "allow" and c["autoupdate"] is False
    secret = t / ".mkagentbox-opencode-trustedtokens" / "agent.secret"
    assert secret.read_text() == "tok-123\n" and stat.S_IMODE(secret.stat().st_mode) == 0o600
    assert "tok-123" not in "".join(f.read_text() for f in t.rglob("*")
                                    if f.is_file() and ".git/" not in str(f) and f != secret)
    assert ".mkagentbox-opencode-trustedtokens/" in (t / ".gitignore").read_text()       # agent.secret too
    assert "Token:  stored in .mkagentbox-opencode-trustedtokens/agent.secret" in r.out
    assert net.requests[0] == ("https://api.trustedtokens.eu/v1/models", {"Authorization": "Bearer tok-123"})
    start = t / "start-opencode-trustedtokens.sh"
    assert f'GENERATOR_VERSION="{VERSION}"' in start.read_text()
    subprocess.run(["bash", "-n", str(start)], check=True)  # noqa: S603, S607 - fixed tool from PATH, no shell
    assert (t / ".mkagentbox-opencode-trustedtokens" / ".gitignore").read_text() == "*\n"
    assert "/agent-space/" in (t / ".gitignore").read_text()
    state = json.loads((t / ".mkagentbox-opencode-trustedtokens" / "setup.json").read_text())
    assert state["endpoint"] == "trustedtokens" and state["agent"] == "opencode"


def test_openrouter_and_trustedtokens(run, net, tmp_path):
    r = run("new", "opencode", str(tmp_path / "or"), answers="2\nk\n1\n\n")
    assert r.code == 0, r.out
    p = cfg(tmp_path / "or", "openrouter")["provider"]["openrouter"]
    assert p["npm"] == "@ai-sdk/openai-compatible" and p["options"]["apiKey"] == "{env:MKAGENTBOX_LLM_TOKEN}"
    assert "headers" not in p["options"]
    net.models = {"data": [
        {"id": "zai-org/GLM-5.3", "architecture": {"output_modalities": ["text"]}},
        {"id": "BAAI/bge", "architecture": {"output_modalities": ["embeddings"]}},
        {"id": "openai/gpt-oss-120b"}]}
    r = run("new", "opencode", str(tmp_path / "tt"), answers="1\nk\n2\n\n")
    c = cfg(tmp_path / "tt", "trustedtokens")
    assert sorted(c["provider"]["trustedtokens"]["models"]) == ["openai/gpt-oss-120b", "zai-org/GLM-5.3"]
    assert c["model"] == "trustedtokens/zai-org/GLM-5.3"


def test_rerun_keeps_manual_keys_and_autoupdate(run, tmp_path):
    t = tmp_path / "p"
    run("new", "opencode", str(t), answers="1\nk\n2\n\n")
    path = t / ".mkagentbox-opencode-trustedtokens" / "opencode.json"
    c = json.loads(path.read_text())
    c["mcp"] = {"demo": {"type": "local", "command": ["true"]}}
    c["autoupdate"] = "notify"
    path.write_text(json.dumps(c))
    inode = path.stat().st_ino
    assert run("new", "opencode", str(t), answers="1\nk\n1\n\n").code == 0
    c = json.loads(path.read_text())
    assert c["mcp"]["demo"]["type"] == "local" and c["autoupdate"] == "notify"
    assert c["model"] == "trustedtokens/aaa-model"
    assert path.stat().st_ino == inode          # bind-mounted file keeps its inode


def test_errors(run, net, tmp_path):
    r = run("new", "opencode", str(tmp_path / "a"), answers="1\n", MKAGENTBOX_LLM_TOKEN="k")  # noqa: S106 - fake token
    assert r.code == 1 and "No token entered" in r.out          # the environment is not read
    assert not (tmp_path / "a" / ".mkagentbox-opencode-trustedtokens").exists()
    net.models = Exception("boom")
    r = run("new", "opencode", str(tmp_path / "b"), answers="1\nk\n\n")
    assert r.code == 1 and "That did not work" in r.out and "boom" in r.out
    assert not (tmp_path / "b" / ".mkagentbox-opencode-trustedtokens").exists()
    net.models = {"data": []}
    r = run("new", "opencode", str(tmp_path / "c"), answers="1\nk\n")
    assert r.code == 1 and "No models" in r.out
    r = run("new", "opencode", str(tmp_path / "d"), answers="")
    assert r.code == 1 and "No endpoint selected" in r.out
    with pytest.raises(SystemExit):
        run("new", "nope", str(tmp_path / "e"))


def test_copilot(run, net, tmp_path):
    t = tmp_path / "cp"
    r = run("new", "opencode", str(t), answers="3\n1\n\n")
    assert r.code == 0, r.out
    assert "2 Copilot models" in r.out
    c = cfg(t, "copilot")
    assert c["model"] == "github-copilot/claude-sonnet-5" and "provider" not in c
    assert c["enabled_providers"] == ["github-copilot"]
    assert [(p["effect"], p["resource"]) for p in c["experimental"]["policies"]] == \
        [("deny", "*"), ("allow", "github-copilot")]
    assert not (t / ".mkagentbox-opencode-copilot" / "agent.secret").exists()
    assert 'PROVIDER_SLUG="copilot"' in (t / "start-opencode-copilot.sh").read_text()
    assert "github.com/login/device" in r.out
    assert all("Authorization" not in h for u, h in net.requests if "models.dev" in u)
    net.catalog = Exception("offline")
    t2 = tmp_path / "cp2"
    r = run("new", "opencode", str(t2), answers="3\n\n")
    assert r.code == 0 and "model" not in cfg(t2, "copilot")


def test_confluence_setup_update_remove(run, tmp_path):
    t = tmp_path / "cf"
    r = run("new", "opencode", str(t), answers="2\nk\n1\nhttps://Example.atlassian.net/wiki/x\n")
    assert r.code == 0, r.out
    c = cfg(t, "openrouter")
    assert c["mcp"]["atlassian"]["url"] == "https://mcp.atlassian.com/v2/mcp?tools=all"
    assert c["mcp"]["atlassian"]["oauth"] == {"callbackPort": 19876}
    keys = [k for k in c["permission"] if k.startswith("atlassian")]
    assert keys[0] == "atlassian_*" and c["permission"]["atlassian_*"] == "deny"   # deny first, last match wins
    allowed = [k for k in keys if c["permission"][k] == "allow"]
    assert "atlassian_getConfluence*" in allowed and "atlassian_getJira*" in allowed
    assert not [k for k in allowed if any(w in k.lower() for w in ("create", "update", "move", "execute", "set"))]
    start = t / "start-opencode-openrouter.sh"
    assert 'CONFLUENCE_SITE="https://example.atlassian.net"' in start.read_text()
    subprocess.run(["bash", "-n", str(t / ".mkagentbox-opencode-openrouter" / "confluence-login.sh")], check=True)  # noqa: S603, S607 - fixed tool from PATH, no shell

    path = t / ".mkagentbox-opencode-openrouter" / "opencode.json"
    c["mcp"]["other"] = {"type": "local", "command": ["true"]}
    path.write_text(json.dumps(c, indent=2))
    assert run("update", str(start)).code == 0
    snapshot = path.read_text()
    assert run("update", str(t)).code == 0 and path.read_text() == snapshot     # idempotent
    r = run("update", str(start), CONFLUENCE_SITE="none")             # the environment is not read
    assert r.code == 0 and "atlassian" in json.loads(path.read_text())["mcp"]
    r = run("atlassian", str(start), answers="\n")                   # Enter keeps it
    assert r.code == 0 and "unchanged" in r.out and path.read_text() == snapshot
    r = run("atlassian", str(start), answers="none\n")
    assert r.code == 0 and "removed" in r.out
    c = json.loads(path.read_text())
    assert "atlassian" not in c["mcp"] and c["mcp"]["other"]["type"] == "local"
    assert not [k for k in c["permission"] if k.startswith("atlassian")]
    assert 'CONFLUENCE_SITE=""' in start.read_text()
    r = run("atlassian", str(start), answers="example.com\nexample.atlassian.net\n")   # invalid: asked again
    assert r.code == 0 and "Not a Confluence Cloud site" in r.out
    assert "atlassian" in json.loads(path.read_text())["mcp"]
    assert 'CONFLUENCE_SITE="https://example.atlassian.net"' in start.read_text()


def test_refresh(run, net, tmp_path):
    t = tmp_path / "p"
    run("new", "opencode", str(t), answers="1\nk\n2\n\n")
    start = str(t / "start-opencode-trustedtokens.sh")
    net.models = {"data": [{"id": "claude-opus-5"}, {"id": "claude-opus-6"}, {"id": "aaa-model"}]}
    r = run("refresh", start)
    assert r.code == 0 and "+ claude-opus-6" in r.out and "- claude-sonnet-4" in r.out
    c = cfg(t, "trustedtokens")
    assert sorted(c["provider"]["trustedtokens"]["models"]) == ["aaa-model", "claude-opus-5", "claude-opus-6"]
    assert c["model"] == "trustedtokens/claude-opus-5"
    assert "2) claude-opus-5  (current)" in r.out and "[Enter = 2]" in r.out and "(unchanged)" in r.out
    r = run("refresh", start, answers="\n")   # Enter keeps the current default
    assert r.code == 0 and cfg(t, "trustedtokens")["model"] == "trustedtokens/claude-opus-5"
    r = run("refresh", start, answers="x\n3\n")   # pick another one
    assert r.code == 0 and "Please choose" in r.out and cfg(t, "trustedtokens")["model"] == "trustedtokens/claude-opus-6"
    state = json.loads((t / ".mkagentbox-opencode-trustedtokens" / "setup.json").read_text())
    assert state["default_model"] == "claude-opus-6"
    net.models = {"data": [{"id": "zzz-new"}, {"id": "aaa-model"}]}
    r = run("refresh", start, answers="2\n")
    assert "no longer offered" in r.out and cfg(t, "trustedtokens")["model"] == "trustedtokens/zzz-new"
    assert "(current)" not in r.out and "Enter =" not in r.out
    net.models = {"data": [{"id": "aaa-model"}]}
    r = run("refresh", start)   # gone + no answer: nothing is guessed
    assert r.code == 1 and "No default model selected" in r.out
    net.models = {"data": [{"id": "aaa-model"}, {"id": "zzz-new"}]}
    r = run("refresh", start, answers="\n", MKAGENTBOX_LLM_TOKEN="env")  # noqa: S106 - fake token; the stored token, never the env
    assert r.code == 0 and net.requests[-1][1]["Authorization"] == "Bearer k"
    secret = t / ".mkagentbox-opencode-trustedtokens" / "agent.secret"
    secret.unlink()
    r = run("refresh", start, MKAGENTBOX_LLM_TOKEN="env")  # noqa: S106 - fake token; the stored token, never the env
    assert r.code == 1 and "No token stored" in r.out and "No token entered" in r.out
    r = run("refresh", start, answers="asked\n\n")           # asked, checked and stored
    assert r.code == 0 and "Token stored" in r.out and secret.read_text() == "asked\n"
    assert net.requests[-1][1]["Authorization"] == "Bearer asked"


def test_update_keeps_the_token(run, tmp_path):
    t = tmp_path / "p"
    run("new", "opencode", str(t), answers="1\nk\n2\n\n")
    secret = t / ".mkagentbox-opencode-trustedtokens" / "agent.secret"
    r = run("update", str(t))                       # kept
    assert r.code == 0 and secret.read_text() == "k\n" and "Token stored" not in r.out and "without" not in r.out
    r = run("update", str(t), MKAGENTBOX_LLM_TOKEN="new")  # noqa: S106 - fake token; the environment is not read
    assert r.code == 0 and secret.read_text() == "k\n"
    secret.unlink()
    r = run("update", str(t))                       # none: the setup is still updated, with a hint
    assert r.code == 0 and "No token stored" in r.out and "1 setup(s) without a stored token" in r.out
    assert "mkagentbox token" in r.out
    victim = tmp_path / "victim"
    victim.write_text("host file\n")
    secret.symlink_to(victim)
    r = run("update", str(t))
    assert r.code == 1 and "symlink" in r.out and victim.read_text() == "host file\n"


def test_the_setup_folder_is_private(run, tmp_path):
    t = tmp_path / "p"
    setup = t / ".mkagentbox-opencode-openrouter"
    old_umask = os.umask(0o022)
    try:
        run("new", "opencode", str(t), answers="2\nk\n1\n\n")
        assert stat.S_IMODE(setup.stat().st_mode) == 0o700
        assert stat.S_IMODE((t / "agent-space").stat().st_mode) == 0o755      # not touched (AD-1)
        setup.chmod(0o755)                                                    # a setup from before 6.3.4
        assert run("refresh", str(t), answers="\n").code == 0
        assert stat.S_IMODE(setup.stat().st_mode) == 0o700
    finally:
        os.umask(old_umask)


def test_token_command(run, net, tmp_path):
    t = tmp_path / "p"
    run("new", "opencode", str(t), answers="1\nk\n2\n\n")
    run("new", "opencode", str(t), answers="3\n1\n\n")
    secret = t / ".mkagentbox-opencode-trustedtokens" / "agent.secret"
    start = str(t / "start-opencode-trustedtokens.sh")
    r = run("token", start, answers="new\n")
    assert r.code == 0 and "Token stored" in r.out and secret.read_text() == "new\n"
    assert stat.S_IMODE(secret.stat().st_mode) == 0o600
    assert net.requests[-1][1]["Authorization"] == "Bearer new"     # checked against the endpoint
    r = run("token", start, answers="\n")                         # Enter keeps the stored one
    assert r.code == 0 and "Token unchanged" in r.out and secret.read_text() == "new\n"
    net.models = Exception("401 Unauthorized")
    r = run("token", start, answers="bad\n")                      # not working: asked again, nothing stored
    assert r.code == 1 and r.out.count("That did not work") == 1 and "No token entered" in r.out
    assert secret.read_text() == "new\n"
    net.models = {"data": [{"id": "m"}]}
    r = run("token", str(t), answers="third\n")                   # a folder: the Copilot setup needs none
    assert r.code == 0 and "GitHub Copilot needs no token" in r.out and secret.read_text() == "third\n"
    assert "third" not in "".join(f.read_text() for f in t.rglob("*") if f.is_file() and f != secret)


def test_update_rejects_foreign_paths(run, tmp_path):
    t = tmp_path / "p"
    run("new", "opencode", str(t), answers="1\nk\n2\n\n")
    for name in ("start-other-x.sh", "start-opencode-dev.sh"):
        foreign = tmp_path / name
        foreign.write_text("#!/bin/bash\necho hi\n")
        r = run("update", str(foreign))
        assert r.code == 1 and "is not a start script generated by mkagentbox" in r.out
    # A foreign start-*.sh in a target folder is skipped, not an error.
    (t / "start-opencode-dev.sh").write_text("#!/bin/bash\necho mine\n")
    r = run("update", str(t))
    assert r.code == 0 and "1 setup(s) updated" in r.out
    assert (t / "start-opencode-dev.sh").read_text() == "#!/bin/bash\necho mine\n"
    empty = tmp_path / "empty"
    empty.mkdir()
    assert "No generated start script" in run("update", str(empty)).out


def test_update_handles_every_setup_in_a_folder(run, tmp_path):
    t = tmp_path / "p"
    assert run("new", "opencode", str(t), answers="1\nk\n2\n\n").code == 0
    assert run("new", "opencode", str(t), answers="2\nk\n1\n\n").code == 0
    r = run("update", str(t))
    assert r.code == 0 and "2 setup(s) updated" in r.out
    assert "start-opencode-trustedtokens.sh" in r.out and "start-opencode-openrouter.sh" in r.out


def test_main_exit_codes(run, monkeypatch, capsys):
    r = run()
    assert r.code == 1 and "usage: mkagentbox" in r.out           # no command: the help
    monkeypatch.setattr(cli, "cmd_web", lambda: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert run("web").code == 130
    monkeypatch.setattr(cli, "cmd_web", lambda: (_ for _ in ()).throw(cli.Abort("broken")))
    assert cli.main(["web"]) == 1
    captured = capsys.readouterr()
    assert "✗ Error: broken" in captured.err and "broken" not in captured.out
