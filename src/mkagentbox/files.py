"""File helpers: in-place writes (bind-mounted files must keep their inode),
secrets, template rendering."""

from __future__ import annotations

import errno
import os
import re
import stat
from importlib import resources
from pathlib import Path

from mkagentbox.ui import Abort, printable


def check_inside(path: Path, root: Path) -> Path:
    """Refuse a path the container could have redirected (its data/ folder is
    writable from inside): a symlink, or a path that resolves outside root.
    Otherwise `update` could read or overwrite files elsewhere on the host.
    Only the parent is resolved: the last component may be swapped by the
    container at any time, and resolving it raced with that: realpath of
    Python 3.11/3.12 raised EINVAL when a symlink was replaced between its
    lstat and readlink, and RuntimeError for a symlink loop. Whether it is a
    symlink by the time it is opened, O_NOFOLLOW decides (read_text,
    write_text)."""
    if path.is_symlink() or not path.parent.resolve().is_relative_to(root.resolve()):
        raise Abort(f"{path} is a symlink or points outside {root} – not touching it. "
                    "Remove it (the container may have created it) and run again.")
    return path


def _open(path: Path, flags: int, mode: int = 0o666) -> int:
    """os.open without following a symlink in the last component. What the
    container may have put there instead of a regular file is refused with an
    Abort: a symlink (ELOOP), a socket or a FIFO without a reader (ENXIO), a
    folder (EISDIR, when writing)."""
    try:
        return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, mode)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise Abort(f"{path} is a symlink – not following it. Remove it and run again.") from None
        if exc.errno in (errno.ENXIO, errno.EISDIR):
            raise Abort(f"{path} is not a regular file – not touching it. Remove it and run again.") from None
        raise


def read_text(path: Path) -> str | None:
    """Content of a regular file, None if there is none. Checked and read
    through one descriptor: a symlink the container swaps in after a check is
    refused, not followed (O_NOFOLLOW), and so is anything but a regular file
    (a FIFO would block)."""
    try:
        fd = _open(path, os.O_RDONLY)
    except FileNotFoundError:
        return None
    with os.fdopen(fd) as fh:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Abort(f"{path} is not a regular file – not reading it. Remove it and run again.")
        return fh.read()


def write_text(path: Path, content: str, executable: bool = False) -> bool:
    """Write content in place (same inode – opencode.json is bind-mounted as a
    single file). Returns True if the content changed."""
    old = read_text(path)
    if old != content:
        # Whatever was swapped in after the read is refused too: a symlink or
        # FIFO by _open, anything else that is not a regular file here.
        fd = _open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
        with os.fdopen(fd, "w") as fh:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise Abort(f"{path} is not a regular file – not writing it. Remove it and run again.")
            fh.write(content)
    if executable:
        path.chmod(path.stat().st_mode | 0o111)
    return old != content


def private_dir(path: Path) -> None:
    """Create a folder only its owner may enter (mode 700), or restrict an
    existing one of yours to it; other users' folders are left alone (e.g.
    rootless Docker hands data/ to the container's uid)."""
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = path.stat()
    if st.st_uid == os.geteuid() and st.st_mode & 0o077:
        path.chmod(0o700)


def write_secret(path: Path, content: str) -> None:
    """Create fresh with mode 600 (no window in which the file is readable)."""
    path.unlink(missing_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(content)


def template(name: str) -> str:
    return resources.files("mkagentbox").joinpath(f"templates/{name}").read_text()


_PLACEHOLDER = re.compile(r"@@([A-Z0-9_]+)@@")


def render(name: str, values: dict[str, str]) -> str:
    """Replace @@KEY@@ in a template. A line that consists only of a placeholder
    whose value is empty is dropped (optional help blocks)."""
    out = []
    for line in template(name).splitlines(keepends=True):
        m = _PLACEHOLDER.fullmatch(line.strip())
        if m and values.get(m.group(1)) == "":
            continue
        out.append(_PLACEHOLDER.sub(lambda mm: values[mm.group(1)], line))
    return "".join(out)


_SAFE_HEADER = re.compile(r'^[^"$`\\\n]*$')


def header_vars(pairs: dict[str, str]) -> str:
    """NAME="value" lines for a start script header (read back by `update`)."""
    for key, value in pairs.items():
        if not _SAFE_HEADER.match(value):
            raise Abort(f"{key} cannot go into the start script: '{printable(value)}' contains a line break, "
                        '" $ \\ or a backtick. Check the setup\'s setup.json.')
    return "".join(f'{k}="{v}"\n' for k, v in pairs.items())


def read_header_var(script: Path, name: str) -> str | None:
    m = re.search(rf'^{name}="([^"]*)"$', script.read_text(), re.MULTILINE)
    return m.group(1) if m else None
