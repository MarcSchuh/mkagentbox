"""scripts/build-pyz.sh and scripts/build-deb.sh: one zipapp file that runs
with a plain python3, packaged as /usr/bin/mkagentbox."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mkagentbox import VERSION

ROOT = Path(__file__).resolve().parent.parent
needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="the build needs uv")


def isolated(app: Path, cwd: Path):
    """Run app with an isolated interpreter: no repo, no venv, no site-packages."""
    env = {"PATH": "/usr/bin:/bin", "NO_COLOR": "1", "HOME": str(cwd)}
    return lambda *a: subprocess.run([sys.executable, "-I", str(app), *a], check=False, capture_output=True,  # noqa: S603 - runs the script under test, no shell
                                     text=True, cwd=cwd, env=env)


@needs_uv
def test_zipapp_runs_on_its_own(run, tmp_path):
    out = tmp_path / "out" / "mkagentbox.pyz"
    res = subprocess.run([str(ROOT / "scripts" / "build-pyz.sh")], check=False, capture_output=True, text=True,  # noqa: S603 - runs the script under test, no shell
                         env={**__import__("os").environ, "OUT": str(out)})
    assert res.returncode == 0, res.stderr
    assert out.read_bytes().startswith(b"#!/usr/bin/env python3\n")
    app = tmp_path / "mkagentbox"
    shutil.copy(out, app)
    pyz = isolated(app, tmp_path)
    assert pyz("--version").stdout.strip() == VERSION
    assert run("new", "hermes", str(tmp_path / "h"), answers="2\ntok\n1\n\n").code == 0
    config = tmp_path / "h" / ".mkagentbox-hermes-openrouter" / "data" / "config.yaml"
    config.unlink()
    res = pyz("update", str(tmp_path / "h"))        # templates + ruamel.yaml from inside the zip
    assert res.returncode == 0, res.stderr
    assert "openrouter" in config.read_text()


@needs_uv
@pytest.mark.skipif(shutil.which("dpkg-deb") is None, reason="needs dpkg-deb")
def test_deb_package(tmp_path):
    res = subprocess.run([str(ROOT / "scripts" / "build-deb.sh")], check=False, capture_output=True, text=True)  # noqa: S603 - runs the script under test, no shell
    assert res.returncode == 0, res.stderr
    deb = ROOT / "dist" / f"mkagentbox_{VERSION}_all.deb"
    field = lambda name: subprocess.run(["dpkg-deb", "-f", str(deb), name], capture_output=True,  # noqa: S603, S607 - fixed tool from PATH, no shell
                                        text=True, check=True).stdout.strip()
    assert field("Package") == "mkagentbox" and field("Version") == VERSION
    assert field("Architecture") == "all" and field("Depends") == "python3 (>= 3.11)"
    subprocess.run(["dpkg-deb", "-x", str(deb), str(tmp_path / "root")], check=True)  # noqa: S603, S607 - fixed tool from PATH, no shell
    app = tmp_path / "root" / "usr" / "bin" / "mkagentbox"
    assert app.stat().st_mode & 0o111
    assert app.read_bytes().startswith(b"#!/usr/bin/python3\n")
    assert (tmp_path / "root" / "usr" / "share" / "doc" / "mkagentbox" / "copyright").is_file()
    rule = (tmp_path / "root" / "etc" / "apt" / "apt.conf.d" / "51mkagentbox").read_text()
    assert ('Unattended-Upgrade::Origins-Pattern:: '
            '"site=marcschuh.github.io,origin=mkagentbox,label=mkagentbox,component=main";') in rule
    # apt pinning: from the apt repository's host only mkagentbox at the normal priority.
    prefs = tmp_path / "root" / "etc" / "apt" / "preferences.d" / "mkagentbox"
    assert prefs.stat().st_mode & 0o777 == 0o644
    records = [dict(line.split(": ", 1) for line in block.splitlines() if not line.startswith("Explanation:"))
               for block in prefs.read_text().strip().split("\n\n")]
    assert records == [
        {"Package": "mkagentbox", "Pin": 'origin "marcschuh.github.io"', "Pin-Priority": "500"},
        {"Package": "*", "Pin": 'origin "marcschuh.github.io"', "Pin-Priority": "1"},
    ]
    overrides = (tmp_path / "root" / "usr" / "share" / "lintian" / "overrides" / "mkagentbox").read_text()
    assert "mkagentbox: package-installs-apt-preferences [etc/apt/preferences.d/mkagentbox]\n" in overrides
    conffiles = subprocess.run(["dpkg-deb", "-I", str(deb), "conffiles"], capture_output=True, text=True, check=True)  # noqa: S603, S607 - fixed tool from PATH, no shell
    assert conffiles.stdout.split() == ["/etc/apt/apt.conf.d/51mkagentbox", "/etc/apt/preferences.d/mkagentbox"]
    recommends = [r.strip() for r in field("Recommends").split(",")]
    assert "unattended-upgrades" in recommends and "curl" in recommends   # curl: OpenCode's minimum release age
    assert field("Maintainer") == "Marc Schuh <65488059+MarcSchuh@users.noreply.github.com>"
    assert field("Homepage") == "https://github.com/MarcSchuh/mkagentbox"
    assert isolated(app, tmp_path)("--version").stdout.strip() == VERSION


def test_readme_install_block():
    """The copy-paste block in the README (the pipeline runs it after every release)."""
    text = (ROOT / "README.md").read_text()
    block = text.split("<!-- install-begin")[1].split("<!-- install-end")[0]
    code = block.split("```bash\n")[1].split("```")[0]
    # One parenthesized command: bash parses it completely before it runs, so
    # pasted lines are not taken as input of the first command; R stays out of the shell.
    assert code.startswith("( R=https://marcschuh.github.io/mkagentbox\n") and code.rstrip().endswith(")")
    subprocess.run(["bash", "-n"], input=code, text=True, check=True)  # noqa: S607 - tool from PATH
    assert "VERSION_CODENAME" in code and "Architectures: all" in code and "Signed-By:" in code
    # Named, not only recommended: apt skips a Recommends that needs an upgrade of an installed package.
    assert "apt-get install -y mkagentbox unattended-upgrades " in code
    assert "apt-get install -y mkagentbox unattended-upgrades\n" in (ROOT / "scripts" / "setup-apt.sh").read_text()


@pytest.mark.skipif(not all(map(shutil.which, ("apt-ftparchive", "gpg", "dpkg-deb"))), reason="needs apt-utils, gpg")
def test_apt_repository(tmp_path):
    """scripts/apt-repo.sh: signed suites for Ubuntu (noble, resolute) and Debian
    (bookworm, trixie); a published version cannot be replaced by a different file."""
    env = {**os.environ, "GNUPGHOME": str(tmp_path / "gnupg")}
    env.pop("APT_SIGNING_KEY", None)
    (tmp_path / "gnupg").mkdir(mode=0o700)
    subprocess.run(["gpg", "--batch", "--quiet", "--passphrase", "", "--quick-gen-key", "test", "ed25519", "sign", "never"],  # noqa: S607 - fixed tool from PATH, no shell
                   env=env, check=True, capture_output=True)
    debs = []
    for v in ("1.0.0", "1.1.0"):
        d = tmp_path / f"mkagentbox_{v}_all.deb"
        root = tmp_path / v / "DEBIAN"
        root.mkdir(parents=True)
        root.chmod(0o755)
        root.parent.chmod(0o755)
        (root / "control").write_text(f"Package: mkagentbox\nVersion: {v}\nArchitecture: all\n"
                                      "Maintainer: t <t@example.org>\nDescription: test\n")
        subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(root.parent), str(d)],  # noqa: S603, S607 - fixed tool from PATH, no shell
                       check=True, capture_output=True)
        debs.append(str(d))
    out = tmp_path / "site"
    script = str(ROOT / "scripts" / "apt-repo.sh")
    res = subprocess.run([script, "--no-download", str(out), *debs],  # noqa: S603 - runs the script under test, no shell
                         check=False, env=env, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    descriptions = {
        "noble": "mkagentbox for Ubuntu noble",
        "resolute": "mkagentbox for Ubuntu resolute",
        "bookworm": "mkagentbox for Debian bookworm",
        "trixie": "mkagentbox for Debian trixie",
    }
    for dist, description in descriptions.items():
        release = (out / "dists" / dist / "Release").read_text()
        assert "Origin: mkagentbox\n" in release and f"Codename: {dist}\n" in release
        assert f"Suite: {dist}\n" in release and f"Description: {description}\n" in release
        assert "Architectures: all\n" in release and "MD5Sum" not in release and "SHA256:" in release
        packages = (out / "dists" / dist / "main" / "binary-all" / "Packages").read_text()
        assert "Version: 1.0.0" in packages and "Version: 1.1.0" in packages
        assert "Filename: pool/main/m/mkagentbox/mkagentbox_1.1.0_all.deb" in packages
        subprocess.run(["gpg", "--batch", "--verify", str(out / "dists" / dist / "InRelease")],  # noqa: S603, S607 - fixed tool from PATH, no shell
                       env=env, check=True, capture_output=True)
    assert (out / "mkagentbox.asc").read_text().startswith("-----BEGIN PGP PUBLIC KEY BLOCK-----")

    # The same name with other content: refused (versions are immutable).
    out2 = tmp_path / "site2"
    other = tmp_path / "other" / "mkagentbox_1.0.0_all.deb"
    other.parent.mkdir()
    other.write_bytes(b"different")
    res = subprocess.run([script, "--no-download", str(out2), debs[0], str(other)],  # noqa: S603 - runs the script under test, no shell
                         check=False, env=env, capture_output=True, text=True)
    assert res.returncode == 1 and "immutable" in res.stderr


def bump_repo(tmp_path: Path, unreleased: str) -> Path:
    """A git repository with what scripts/bump-version.sh touches."""
    repo = tmp_path / "repo"
    for rel in ("scripts/bump-version.sh", "scripts/check-version-bump.sh", "src/mkagentbox/__init__.py",
                "src/mkagentbox/templates/opencode/Dockerfile"):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, repo / rel)
    (repo / "CHANGELOG.md").write_text(f"# Changelog\n\n## Unreleased\n\n{unreleased}## 1.0.0 – 2026-01-01\n\n- First.\n")
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git[:3], "init", "-q"], check=True)  # noqa: S603 - git, no shell
    subprocess.run([*git, "add", "-A"], check=True)  # noqa: S603
    subprocess.run([*git, "commit", "-qm", "base"], check=True)  # noqa: S603
    return repo


def test_bump_version_for_a_renovate_image_update(tmp_path):
    repo = bump_repo(tmp_path, "")
    dockerfile = repo / "src/mkagentbox/templates/opencode/Dockerfile"
    new = "node:24-trixie@sha256:" + "b" * 64
    dockerfile.write_text(re.sub(r"^FROM \S+", f"FROM {new}", dockerfile.read_text(), flags=re.MULTILINE))
    r = subprocess.run(["bash", "scripts/bump-version.sh", "patch", "--images"], cwd=repo,  # noqa: S607
                       capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    major, minor, patch = VERSION.split(".")
    bumped = f"{major}.{minor}.{int(patch) + 1}"
    assert f'VERSION = "{bumped}"' in (repo / "src/mkagentbox/__init__.py").read_text()
    log = (repo / "CHANGELOG.md").read_text()
    assert re.search(rf"## Unreleased\n\n## {re.escape(bumped)} – \d{{4}}-\d\d-\d\d\n\n"
                     r"- Container images updated \(Renovate\): `node:24-trixie@sha256:bbbbbbbbbbbb…`\. .*\n\n"
                     r"## 1\.0\.0 – ", log), log


def test_bump_version_keeps_the_unreleased_notes(tmp_path):
    repo = bump_repo(tmp_path, "- A change.\n- Another.\n\n")
    r = subprocess.run(["bash", "scripts/bump-version.sh", "2.0.0"], cwd=repo, capture_output=True, text=True, check=False)  # noqa: S607
    assert r.returncode == 0, r.stderr
    log = (repo / "CHANGELOG.md").read_text()
    assert re.search(r"## Unreleased\n\n## 2\.0\.0 – [-0-9]+\n\n- A change\.\n- Another\.\n\n## 1\.0\.0", log), log
    r = subprocess.run(["bash", "scripts/bump-version.sh", "patch", "--images"], cwd=repo,  # noqa: S607
                       capture_output=True, text=True, check=False)
    assert r.returncode == 1 and "no changed image reference" in r.stderr


def test_version_bump_check(tmp_path):
    """The CI check: a change under src/ or packaging/ needs a higher VERSION and its CHANGELOG section."""
    repo = bump_repo(tmp_path, "- A change.\n\n")
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    base = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603

    def check() -> subprocess.CompletedProcess[str]:
        subprocess.run([*git, "add", "-A"], check=True)  # noqa: S603
        subprocess.run([*git, "commit", "-qm", "change", "--allow-empty"], check=True)  # noqa: S603
        return subprocess.run(["bash", "scripts/check-version-bump.sh", base], cwd=repo,  # noqa: S603, S607
                              capture_output=True, text=True, check=False)

    (repo / "README.md").write_text("docs only\n")
    r = check()
    assert r.returncode == 0 and "no version bump needed" in r.stdout
    (repo / "src/mkagentbox/templates/opencode/Dockerfile").write_text("FROM x\n")
    r = check()
    assert r.returncode == 1 and "is not above the base's" in r.stderr
    init = repo / "src/mkagentbox/__init__.py"
    major, minor, patch = VERSION.split(".")
    init.write_text(init.read_text().replace(f'"{VERSION}"', f'"{major}.{minor}.{int(patch) + 1}"'))
    r = check()
    assert r.returncode == 1 and "CHANGELOG.md has no section" in r.stderr
    init.write_text(init.read_text().replace(f'"{major}.{minor}.{int(patch) + 1}"', f'"{major}.{int(minor) - 1}.9"'))
    r = check()                                                     # lower than the base: no
    assert r.returncode == 1 and "is not above" in r.stderr
    subprocess.run([*git, "checkout", "-q", base, "--", "src/mkagentbox/__init__.py"], check=True)  # noqa: S603
    subprocess.run(["bash", "scripts/bump-version.sh", "minor"], cwd=repo, check=True, capture_output=True)  # noqa: S607
    r = check()
    assert r.returncode == 0 and f"-> {major}.{int(minor) + 1}.0" in r.stdout
