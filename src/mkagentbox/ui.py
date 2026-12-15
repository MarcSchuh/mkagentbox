"""Terminal output and prompts. All prompts read sys.stdin line by line, so
tests (and scripted runs) can pipe the answers in."""

from __future__ import annotations

import getpass
import os
import sys
from collections.abc import Sequence


class Abort(Exception):
    """A user-facing error; cli.main prints it and exits with 1."""


def _color() -> bool:
    return sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def _c(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _color() else text


def bold(text: str) -> str:
    return _c("1", text)


def dim(text: str) -> str:
    return _c("2", text)


def printable(text: str) -> str:
    """Folder names and values from the container's files may hold control
    characters (escape sequences); keep them off the terminal."""
    return "".join(c if c.isprintable() else "?" for c in text)


def info(msg: str) -> None:
    print(f"{_c('34', '==>')} {msg}", flush=True)


def ok(msg: str) -> None:
    print(f"{_c('32', '✓')} {msg}", flush=True)


def warn(msg: str) -> None:
    print(f"{_c('33', '!')} {msg}", file=sys.stderr, flush=True)


def ask(prompt: str) -> str | None:
    """One line from stdin (stripped), None on EOF."""
    print(prompt, end="", flush=True)
    line = sys.stdin.readline()
    if not line:
        print(flush=True)
        return None
    return line.strip()


def ask_secret(prompt: str) -> str | None:
    """Like ask, but on a terminal the input is not echoed (and so never lands
    in the shell history). None on EOF."""
    if not sys.stdin.isatty():
        return ask(prompt)
    try:
        return getpass.getpass(prompt).strip()
    except EOFError:
        print(flush=True)
        return None


def choose(title: str, options: Sequence[str], prompt: str = "Selection (number): ",
           default: int | None = None) -> int | None:
    """Numbered menu like bash 'select'. Returns the 0-based index, None on EOF.
    With a default (0-based index) that entry is marked, and Enter or EOF picks it."""
    print(f"\n{bold(title)}")
    for i, opt in enumerate(options, 1):
        mark = f"  {dim('(current)')}" if default == i - 1 else ""
        print(f"{i:>3}) {opt}{mark}")
    if default is not None:
        prompt = f"{prompt.rstrip().rstrip(':')} [Enter = {default + 1}]: "
    while True:
        answer = ask(_c("34", prompt))
        if default is not None and not answer:
            return default
        if answer is None:
            return None
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return int(answer) - 1
        warn(f"Please choose 1–{len(options)}.")
