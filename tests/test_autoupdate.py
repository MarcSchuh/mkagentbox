"""mkagentbox autoupdate: run by the start scripts before every start."""

import json

import pytest

from mkagentbox import VERSION, cli, files


def setup(run, tmp_path, agent="opencode", answers="1\n1\n\n", token="tok"):  # noqa: S107 - fake token
    t = tmp_path / agent
    if token:   # the token is asked right after the endpoint
        answers = answers.replace("\n", f"\n{token}\n", 1)
    assert run("new", agent, str(t), answers=answers).code == 0
    script = next(t.glob("start-*.sh"))
    state = next(t.glob(".mkagentbox-*/setup.json"))
    return script, state


def age_models_check(state, seconds=cli.MODELS_CHECK_INTERVAL + 1):
    data = json.loads(state.read_text())
    data["models_checked"] -= seconds
    state.write_text(json.dumps(data))


def set_generator(script, version):
    files.write_text(script, script.read_text().replace(f'GENERATOR_VERSION="{VERSION}"',
                                                        f'GENERATOR_VERSION="{version}"'))


@pytest.mark.parametrize(("a", "b", "newer"), [
    ("5.10.0", "5.9.0", True), ("6.0.0", "5.99.99", True), ("5.2.1", "5.2.0", True), ("5.2", "5.2.0", False),
    ("5.2.0", "5.2.0", False), ("5.1.9", "5.2.0", False), ("5.2.0rc1", "5.1.0", False), ("", "5.1.0", False),
    ("5.2.0", "bash 2.3", False), ("5.3.0", "", False),
])
def test_is_newer(a, b, newer):
    assert cli.is_newer(a, b) is newer


def test_nothing_to_do(run, tmp_path, net):
    script, _ = setup(run, tmp_path)
    before = len(net.requests)
    r = run("autoupdate", str(script))
    assert r.code == 1 and r.out == ""
    assert len(net.requests) == before            # model list was checked by `new` just now


def test_older_generator_is_updated(run, tmp_path):
    script, _ = setup(run, tmp_path, agent="hermes", answers="1\n1\nexample.atlassian.net\n")
    set_generator(script, "5.0.0")
    r = run("autoupdate", str(script))
    assert r.code == 0, r.out                     # rewritten: the start script re-executes itself
    assert "this setup is from 5.0.0 – updating it" in r.out and f"Setup updated to {VERSION}" in r.out
    assert files.read_header_var(script, "GENERATOR_VERSION") == VERSION
    assert files.read_header_var(script, "CONFLUENCE_SITE") == "https://example.atlassian.net"


def test_newer_generator_is_left_alone(run, tmp_path, net):
    script, state = setup(run, tmp_path)
    set_generator(script, "999.0.0")
    age_models_check(state)
    before, text = len(net.requests), script.read_text()
    assert run("autoupdate", str(script)).code == 1
    assert script.read_text() == text and len(net.requests) == before


def test_failed_update_does_not_block_the_start(run, tmp_path):
    script, state = setup(run, tmp_path)
    set_generator(script, "5.0.0")
    state.write_text("{broken")
    r = run("autoupdate", str(script))
    assert r.code == 1 and "Automatic update skipped" in r.out and "Traceback" not in r.out


def test_model_list_once_a_day(run, tmp_path, net):
    script, state = setup(run, tmp_path)
    config = script.parent / ".mkagentbox-opencode-trustedtokens" / "opencode.json"
    net.models = {"data": [{"id": "claude-opus-5"}, {"id": "aaa-model"}, {"id": "claude-new-6"}]}
    age_models_check(state)
    r = run("autoupdate", str(script))
    assert r.code == 1, r.out                     # the start script itself is unchanged
    assert "Model list updated: +claude-new-6, -claude-sonnet-4" in r.out
    assert "claude-new-6" in config.read_text() and "claude-sonnet-4" not in config.read_text()
    saved = json.loads(state.read_text())
    assert saved["default_model"] == "aaa-model" and "claude-new-6" in saved["models"]
    before = len(net.requests)
    assert run("autoupdate", str(script)).out == ""
    assert len(net.requests) == before            # checked today already


def test_vanished_default_model_needs_a_choice(run, tmp_path, net):
    script, state = setup(run, tmp_path)
    net.models = {"data": [{"id": "claude-opus-5"}]}
    age_models_check(state)
    r = run("autoupdate", str(script))
    assert "'aaa-model' is no longer offered" in r.out and "mkagentbox refresh" in r.out
    assert "aaa-model" in json.loads(state.read_text())["models"]     # unchanged


@pytest.mark.parametrize("case", ["offline", "no token", "copilot"])
def test_model_check_skipped_quietly(run, tmp_path, net, case):
    if case == "copilot":
        script, state = setup(run, tmp_path, answers="3\n1\n\n", token="")
    else:
        script, state = setup(run, tmp_path)
    age_models_check(state)
    if case == "offline":
        net.models = OSError("network down")
    if case == "no token":
        next(script.parent.glob(".mkagentbox-*/agent.secret")).unlink()
    before = len(net.requests)
    r = run("autoupdate", str(script), MKAGENTBOX_LLM_TOKEN="tok")  # noqa: S106 - fake token; never taken from the shell
    assert r.code == 1 and r.out == ""
    if case == "no token":
        assert len(net.requests) == before


def test_not_a_start_script(run, tmp_path):
    other = tmp_path / "start-foo.sh"
    other.write_text("#!/bin/sh\n")
    assert run("autoupdate", str(other)).code == 1


def test_update_keeps_the_stored_token(run, tmp_path):
    # A token exported in the shell (maybe another endpoint's) must not replace it.
    script, _ = setup(run, tmp_path, token="stored")  # noqa: S106 - fake token
    set_generator(script, "5.0.0")
    assert run("autoupdate", str(script), MKAGENTBOX_LLM_TOKEN="other").code == 0  # noqa: S106 - fake token
    assert (script.parent / ".mkagentbox-opencode-trustedtokens" / "agent.secret").read_text() == "stored\n"
