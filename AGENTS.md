# Notes for coding agents

Read `CONTRIBUTING.md` first (layout, invariants, tests, releasing). This file
records **architecture decisions**: they are deliberate, not oversights. Do not
"fix" them, and do not propose changing them in reviews, unless the maintainer
asks to revisit one.

## Architecture decisions

### AD-1: OpenCode runs as root in its container

- **Decision:** The OpenCode container runs OpenCode as root (`templates/opencode/entrypoint.sh`, no `USER`, no uid switch, `umask 0000`).
- **Why:** OpenCode must be able to install anything it needs at any time (`apt-get`, `npm -g`, `pip`/`pipx`, `uv`) without sudo hurdles. Agents work more reliably when installs just work.
- **Accepted trade-off:** Files OpenCode creates in `agent-space/` belong to root on the host and are world-writable (so the host user can still edit and delete them). `SECURITY.md` documents this; `agent-space/` is expendable by design.
- **Do not:** switch OpenCode to the host uid (like Hermes), add `--user`, `setpriv`/`gosu`/`su`, or tighten the umask – not even as a "security fix". A test (`test_opencode_runs_as_root_on_purpose`) guards this.
- **History:** a review proposed the host uid with passwordless sudo (2026-11); the maintainer rejected it.

## Working on this repo

- Before committing: `uv run pytest -q`, `uv run ruff check`, `uv run mypy`, `uv run shellcheck mkagentbox scripts/*.sh`.
- Changes go to a branch `agent/<topic>` and a pull request against `main`; do not push to `main`.
- **Always bump the version in the same pull request** when it changes anything users get (code, templates, generated files, behaviour) – never leave it to after the merge. Setups only update themselves when the installed version is newer (`mkagentbox autoupdate`), and published versions are immutable.
  - `VERSION` in `src/mkagentbox/__init__.py`, semver: breaking change → major, new feature → minor, fix → patch. Texts that name a version ("since 6.0", "removed in 7.0") must match it.
  - `CHANGELOG.md`: the entries go into a section `## <version> – <date>` below an empty `## Unreleased`.
  - Say the new version in the pull request description. Docs-, test- or CI-only changes need no bump.
  - History: 6.0 was merged still saying 5.6.0; the bump had to follow in a separate pull request.
- **A merge publishes nothing. Only a tag `v<version>` on `main` does** (`publish` in `.github/workflows/ci.yml` runs only for `refs/tags/v*` and refuses tags that are not on `main`). Nothing tags automatically. The maintainers allow agents to tag with the token they provide. Right after a pull request with a version bump is merged:
  1. Fetch `main`. Check that `VERSION` in the merge commit is the new version and that the tag `v<version>` does not exist yet.
  2. Tag the merge commit like `scripts/release.sh` does, with the changelog section as the message: `git tag -a v<version> <merge commit> -m "mkagentbox <version>"$'\n\n'"<changelog entries>"`. Push only the tag (`git push <remote> v<version>`).
  3. Wait for the tag's pipeline: `publish`, `pages`, `verify (24.04)` and `verify (26.04)` must be green, and the GitHub release `v<version>` must exist. If anything fails, report it. Published versions are immutable, so a fix needs a new version, not a moved tag.
  4. Only then say "<version> is published". Until then say "merged, not published yet". In the pull request description write "after the merge I tag v<version>; the tag publishes".
  - Never move, delete or re-push an existing tag (the tag ruleset refuses it anyway). Never push to `main`, and never run `scripts/release.sh` (it commits and pushes `main`).
  - If several bumps were merged without tags, tag only the newest one. The versions in between are then never published, so say so.
- **Check how something works before you claim it.** Statements about the release, the pipeline or the configuration ("merging publishes", "the version is in pyproject.toml") must be checked against the files that do it (`ci.yml`, `scripts/release.sh`, `pyproject.toml`), not taken from notes or memory. Before reporting success, look at the result: the tag, the pipeline status, the release.
  - History: in an earlier repository, three versions were merged as "merging publishes", based on an unchecked note that tags are set automatically. Nothing was published until the last of them was tagged; the other two were never published on their own.
