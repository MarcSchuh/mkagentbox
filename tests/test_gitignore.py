import os
import subprocess

from mkagentbox import gitignore

NAMES = ["agent-space/", ".mkagentbox-opencode-trustedtokens/", "start-opencode-trustedtokens.sh"]


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)  # noqa: S603, S607 - fixed tool from PATH, no shell


def repo(path):
    path.mkdir(parents=True, exist_ok=True)
    git("init", "-q", cwd=path)
    return path


def test_has_entry(tmp_path):
    gi = tmp_path / ".gitignore"
    gi.write_text("node_modules\nagent-space\n  /.mkagentbox-opencode-trustedtokens/  \n# /commented/\n!/negated/\n")
    assert gitignore.has_entry(gi, "/agent-space/")
    assert gitignore.has_entry(gi, "/.mkagentbox-opencode-trustedtokens/")
    assert not gitignore.has_entry(gi, "/commented/")
    assert not gitignore.has_entry(gi, "/negated/")
    assert not gitignore.has_entry(tmp_path / "missing", "x")


def test_repo_root_idempotent_and_effective(tmp_path):
    root = repo(tmp_path / "r")
    gitignore.ensure(root, NAMES)
    text = (root / ".gitignore").read_text()
    assert text.count("\n/") == 3 and gitignore.MARK_BEGIN in text
    (root / "agent-space").mkdir()
    (root / "agent-space" / "f").touch()
    (root / "start-opencode-trustedtokens.sh").touch()
    assert git("check-ignore", "-q", "agent-space/f", cwd=root).returncode == 0
    assert git("check-ignore", "-q", "start-opencode-trustedtokens.sh", cwd=root).returncode == 0
    gitignore.ensure(root, NAMES)
    assert (root / ".gitignore").read_text() == text


def test_second_setup_appends_into_block(tmp_path):
    root = repo(tmp_path / "r")
    gitignore.ensure(root, NAMES)
    gitignore.ensure(root, ["agent-space/", ".mkagentbox-hermes-openrouter/", "start-hermes-openrouter.sh"])
    lines = (root / ".gitignore").read_text().splitlines()
    assert lines.count(gitignore.MARK_BEGIN) == 1 and lines[-1] == gitignore.MARK_END
    assert lines.count("/agent-space/") == 1 and len([l for l in lines if l.startswith("/")]) == 5


def test_missing_trailing_newline_and_partial_entries(tmp_path):
    root = repo(tmp_path / "r")
    (root / ".gitignore").write_text("dist")
    gitignore.ensure(root, NAMES)
    assert (root / ".gitignore").read_text().splitlines()[:2] == ["dist", gitignore.MARK_BEGIN]
    root2 = repo(tmp_path / "r2")
    (root2 / ".gitignore").write_text("agent-space\n  .mkagentbox-opencode-trustedtokens/  \n")
    gitignore.ensure(root2, NAMES)
    assert (root2 / ".gitignore").read_text().count("\n/") == 1


def test_no_repo_and_subfolder(tmp_path, capsys):
    plain = tmp_path / "plain"
    plain.mkdir()
    assert gitignore.ensure(plain, NAMES) is None and not (plain / ".gitignore").exists()
    root = repo(tmp_path / "r")
    sub = root / "sub" / "proj"
    sub.mkdir(parents=True)
    assert gitignore.ensure(sub, NAMES) is not None
    assert (root / ".gitignore").read_text().count("/sub/proj/") == 3
    assert "not its root" in capsys.readouterr().err


def test_symlinked_target_gets_relative_entries(tmp_path):
    root = repo(tmp_path / "r")
    (root / "sub" / "proj").mkdir(parents=True)
    link = tmp_path / "link"
    os.symlink(root, link)
    gitignore.ensure(link / "sub" / "proj", NAMES)
    text = (root / ".gitignore").read_text()
    assert text.count("/sub/proj/") == 3 and "link" not in text


def test_worktree_counts_as_root(tmp_path):
    base = repo(tmp_path / "base")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "i", cwd=base)
    wt = tmp_path / "wt"
    git("worktree", "add", "-q", str(wt), "-b", "b", cwd=base)
    assert (wt / ".git").is_file()
    assert gitignore.ensure(wt, NAMES) == wt and (wt / ".gitignore").exists()


def test_warns_about_tracked_files(tmp_path, capsys):
    root = repo(tmp_path / "r")
    (root / "agent-space").mkdir()
    (root / "agent-space" / "x").touch()
    git("add", "-Af", cwd=root)
    gitignore.ensure(root, NAMES)
    err = capsys.readouterr().err
    assert "already tracked" in err and "rm -r --cached" in err

