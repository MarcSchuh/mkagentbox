# Changelog

Versions are tags `v<version>`; each one is published as a GitHub release and
in the apt repository (see CONTRIBUTING.md, "Releasing"). `scripts/release.sh`
turns "Unreleased" into the release's section.

## Unreleased

## 6.3.1 – 2026-12-15

First public release on GitHub. mkagentbox was developed in an internal repository before; this version has the same features as its 6.3.1, except:

- Endpoints: TrustedTokens, OpenRouter and GitHub Copilot. The two company-internal proxy endpoints are not included.
- No migration of setups from the predecessor yolo-agent or from the earlier bash generators (`mkagentbox update` no longer renames or imports them), and no hints for options and environment variables that older versions used.
- Installation: a signed apt repository on GitHub Pages (<https://marcschuh.github.io/mkagentbox>), without login. Every release on GitHub carries the `.deb`, the `.pyz`, an SBOM and `SHA256SUMS`.
