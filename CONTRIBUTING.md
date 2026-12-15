# Contributing

- Fork the repo, push a branch to your fork and open a pull request against `main`. The pipeline of a first-time contributor's pull request starts once a maintainer approves it.
- `main` is protected (repository ruleset): changes come in through pull requests, no force-push, no deletion. Only the maintainers merge: [@MarcSchuh](https://github.com/MarcSchuh) (owner; the only one who may push directly) and [@MarcSchuhTNG](https://github.com/MarcSchuhTNG).
- A pull request can be merged once these checks are green: `test`, `lint`, `test (bash 3.2)`, `install (24.04)`, `install (26.04)`. Run `uv run pytest`, `uv run ruff check` and `uv run mypy` locally first.
- Add a line under `## Unreleased` in `CHANGELOG.md` for user-visible changes.
- Tags `v*` are protected too: once pushed, they cannot be moved or deleted. A tag publishes a package, so only the maintainers release (see `AGENTS.md` for agents). A merge alone publishes nothing.
- Architecture decisions (deliberate; do not revert them in a pull request): `AGENTS.md`.

## Development

```
mkagentbox                       dev wrapper: uv run --project <repo> mkagentbox "$@" (needs uv)
scripts/build-pyz.sh             dist/mkagentbox.pyz: single-file zipapp (templates + ruamel.yaml inside)
scripts/build-deb.sh             dist/mkagentbox_<version>_all.deb: the zipapp as /usr/bin/mkagentbox
scripts/release.sh               bump version, test, commit, tag, push -> the pipeline publishes
scripts/github-release.sh        GitHub release of a tag with .deb, .pyz, SBOM, SHA256SUMS (pipeline)
scripts/apt-repo.sh              signed apt repository (noble + resolute) from all releases, for GitHub Pages (pipeline)
scripts/setup-apt.sh             for users: add the apt repository and install
scripts/github-setup.sh          for the owner, once: signing key, rulesets, Pages, environments, Actions settings
scripts/install-uv.sh            CI: pinned uv, checked by sha256 (Renovate bumps it)
scripts/sbom.py                  CycloneDX SBOM of the package (pipeline, on release)
packaging/                       Debian control + copyright templates, the unattended-upgrades rule
.github/workflows/ci.yml         tests, package build, install tests, publishing
renovate.json                    Renovate (GitHub App): bumps pinned actions, digests, uv, uv.lock
src/mkagentbox/
  cli.py                         commands new/token/atlassian/update/refresh and their flow
  endpoints.py                   THE endpoint table (add or change endpoints here only)
  models.py                      GET /models, Copilot catalog (models.dev); http_get is the test seam
  confluence.py                  Atlassian MCP URL, read-only tool allowlist (Confluence + Jira)
  state.py                       setup.json
  gitignore.py, files.py, ui.py
  agents/base.py                 adapter contract: names, tokens, write_config / write_runtime,
                                 start script rendering, loading a setup
  agents/{opencode,hermes}.py    map a Setup onto each agent's config format
  templates/<agent>/             start.sh, Dockerfile, … (@@KEY@@ placeholders, rendered by files.render)
  templates/common/              snippets of both start scripts: preamble.sh (die, hash12, autoupdate, --help), token.sh
tests/                           pytest
```

```bash
uv run pytest                                        # all tests: no network, no docker, no real tokens
uv run ruff check && uv run shellcheck mkagentbox scripts/*.sh   # lint (the tests shellcheck the generated scripts)
TEST_BASH=/opt/bash-3.2/bin/bash uv run pytest tests/test_start_scripts.py
uv run mutmut run && uv run mutmut results           # mutation tests (~2 min with 8 cores)
./mkagentbox --help                                  # run the checkout
```

**Mutation tests** ([mutmut](https://mutmut.readthedocs.io)) cover the core logic: `cli.py`, `agents/base.py`, `state.py`, `files.py`, `gitignore.py` (config: `[tool.mutmut]` in `pyproject.toml`). The pipeline runs them weekly and on demand and reports the score; surviving mutants are listed with `uv run mutmut results`, shown with `uv run mutmut show <name>`. Most survivors change only message texts.

**Invariants – keep these when changing things:**
- **Managed keys only:**
  - Adapters merge their keys into existing configs. User additions (e.g. other MCP servers, comments in `config.yaml`) must survive, and `update` must be idempotent (there are tests for both).
  - Hermes owns `config.yaml`: change it only through ruamel round-trip.
- **Start scripts:**
  - Must stay portable: bash 3.2 plus BSD userland (no `mapfile`, `${x,,}`, `xargs -r`, `sed -i`, `sha1sum`).
  - `tests/test_start_scripts.py` lints for these; run the tests with `TEST_BASH=/path/to/bash-3.2` to verify for real (the pipeline does, job `test (bash 3.2)`).
  - Generated scripts must pass `shellcheck` (also a test). Unused `NAME="value"` header lines are fine.
  - Their header comment (up to the first blank line) *is* their `--help`.
  - The `NAME="value"` header lines are read back by `update`. Values must not contain `" $ \` or backticks.
- **Generated content stays stable:**
  - `opencode.json` is bind-mounted as a single file. Write it in place, keeping its inode (`files.write_text`).
  - The OpenCode `Dockerfile` and `entrypoint.sh` hash is part of the image tag, so any change triggers a rebuild for every user. Change them only deliberately (last change: 5.6.0, Node 24 on Debian 13).
  - The `.gitignore` markers (`gitignore.MARK_BEGIN`/`MARK_END`) must not change; existing blocks are found by them.
  - **OpenCode runs as root in its container – by decision, not by oversight.** It must be able to install anything (apt-get, `npm -g`, pip) without sudo hurdles. Do not switch it to the host uid (as Hermes does), not even as a security fix; the trade-off (root-owned, world-writable files in `agent-space/`, see SECURITY.md) is accepted. Reviews should not propose it again. Architecture decision AD-1 in `AGENTS.md`.
- **Deprecated, removed in 7.0:**
  - OpenCode 1.x pins (`opencode-ai`, `OC_MAJOR`). Then `opencode.json` moves to the V2 format (`policies` instead of `experimental.policies`, no `enabled_providers`).
- **Generated files:** Never edit generated files in a target expecting the edits to persist. Change templates or adapters, then run `mkagentbox update`.

## Releasing

1. Describe the changes under `## Unreleased` in `CHANGELOG.md` and commit.
2. `scripts/release.sh patch` (or `minor`, `major`, `x.y.z`). It sets `VERSION` in `src/mkagentbox/__init__.py`, dates the changelog section, runs the tests and the package build, commits, tags `v<version>` and pushes `main` and the tag (as the owner, who may push to `main`).
   Otherwise the version bump goes through a pull request; after the merge, a maintainer tags the merge commit and pushes only the tag (see `AGENTS.md`). Nothing tags automatically: without the tag, nothing is published.
3. The pipeline sees the tag: tests, package build, install test on Ubuntu 24.04 and 26.04, then the GitHub release, the apt repository on GitHub Pages and a final `apt install` from it. Users get the new version with `apt upgrade` or automatically (unattended-upgrades).

**Pipeline** (`.github/workflows/ci.yml`): every push to `main` and every pull request runs the tests (also with bash 3.2), ruff, mypy and shellcheck, and builds and install-tests the package (from a signed apt repository built like the real one, with a throwaway key). Only tags `v*` publish:
- `publish` (environment `release`): checks that the tag matches `VERSION` and is on `main`, creates the GitHub release `v<version>` with the `.deb`, the `.pyz`, a CycloneDX SBOM (`mkagentbox.cdx.json`) and `SHA256SUMS` (a draft first, published once all files are attached), then builds the apt repository from the `.deb`s of *all* releases (each checked against its release's `SHA256SUMS`) and signs it with `APT_SIGNING_KEY`.
- `pages` (environment `github-pages`): deploys it to <https://marcschuh.github.io/mkagentbox>.
- `verify (24.04)`, `verify (26.04)`: run the README install block like a user, check that `unattended-upgrades` updates the previous version to the new one, and run `scripts/setup-apt.sh`.

Versions are immutable: releases are immutable (repository setting) and tags `v*` cannot be moved, so a fix needs a new version. The one-time setup of the repository (signing key, rulesets, Pages, environments, Actions settings) is `scripts/github-setup.sh`, run by the owner.

**Signing key:** an ed25519 OpenPGP key without passphrase, only in the secret `APT_SIGNING_KEY` of the environment `release` (only tags `v*` may deploy to it) and in the owner's offline backup. Users trust its public key (`mkagentbox.asc` on the Pages site). Losing it means a new key that every user has to install again; a leaked key means the same, plus a warning.

**Supply chain:** CI actions are pinned by commit, images by digest, uv by version and sha256, Python dependencies by `uv.lock` (with hashes, also for the ruamel.yaml bundled into the package). Renovate opens pull requests for updates. Workflows get a read-only token by default; only `publish` may write releases and only `pages` may deploy. The images and OpenCode in *generated* setups are deliberately not pinned: they update on every start.
