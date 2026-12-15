"""Keep agent-space/, the setup folder and the start script out of git
(idempotent managed block in the repo's .gitignore)."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path

from mkagentbox.ui import info, ok, warn

MARK_BEGIN = "# >>> mkagentbox >>>"
MARK_END = "# <<< mkagentbox <<<"


def _git(*args: str, cwd: Path) -> str | None:
    try:
        res = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)  # noqa: S603, S607 - git from PATH, no shell
    except FileNotFoundError:
        return None
    return res.stdout.strip() if res.returncode == 0 else None


def has_entry(gitignore: Path, entry: str) -> bool:
    """True if the file lists entry; leading/trailing slashes and surrounding
    spaces are ignored, comments and negations never match."""
    if not gitignore.is_file():
        return False
    want = entry.strip("/")
    for line in gitignore.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and line.strip("/") == want:
            return True
    return False


def find_root(target: Path) -> Path | None:
    """Repo root responsible for target (target itself if it holds .git – a
    file in worktrees/submodules), else the surrounding repo, else None."""
    if (target / ".git").exists():
        return target
    top = _git("rev-parse", "--show-toplevel", cwd=target)
    return Path(top) if top else None


def append_entries(gitignore: Path, entries: list[str]) -> None:
    text = gitignore.read_text() if gitignore.exists() else ""
    lines = text.splitlines()
    if MARK_BEGIN in lines and MARK_END in lines:
        end = lines.index(MARK_END)
        lines[end:end] = entries
        gitignore.write_text("\n".join(lines) + "\n")
        ok(f".gitignore appended ({len(entries)} entry/entries in the existing mkagentbox block).")
        return
    if text and not text.endswith("\n"):
        text += "\n"
    gitignore.write_text(text + "\n".join([MARK_BEGIN, *entries, MARK_END]) + "\n")
    ok(f".gitignore appended: {' '.join(entries)}")


def ensure(target: Path, names: Sequence[str]) -> Path | None:
    """names: paths relative to target (e.g. "agent-space/", "start-….sh").
    Returns the repo root or None."""
    root = find_root(target)
    if root is None:
        info("No git repo detected – .gitignore will not be touched.")
        return None
    # git computes the prefix itself: string slicing breaks behind symlinks.
    rel = "" if root == target else (_git("rev-parse", "--show-prefix", cwd=target) or "")
    if rel:
        warn(f"Target folder is inside repo {root} (not its root) – entries are added there relative to it.")
    gitignore = root / ".gitignore"
    missing = [f"/{rel}{n}" for n in names if not has_entry(gitignore, f"/{rel}{n}")]
    if missing:
        append_entries(gitignore, missing)
    else:
        ok(".gitignore is already complete – nothing to do.")
    tracked = _git("ls-files", "--", *[f"{rel}{n.rstrip('/')}" for n in names], cwd=root)
    if tracked:
        warn("These files are already tracked by git – .gitignore has no effect there:")
        for t in tracked.splitlines():
            warn(f"    {t}")
        warn(f'Fix: git -C "{root}" rm -r --cached <path>')
    return root
