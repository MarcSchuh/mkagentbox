"""scripts/build-pyz.sh and scripts/build-deb.sh: one zipapp file that runs
with a plain python3, packaged as /usr/bin/mkagentbox."""

import os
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
    return lambda *a: subprocess.run([sys.executable, "-I", str(app), *a], check=False, capture_output=True,
                                     text=True, cwd=cwd, env=env)


@needs_uv
def test_zipapp_runs_on_its_own(run, tmp_path):
    out = tmp_path / "out" / "mkagentbox.pyz"
    res = subprocess.run([str(ROOT / "scripts" / "build-pyz.sh")], check=False, capture_output=True, text=True,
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
    res = subprocess.run([str(ROOT / "scripts" / "build-deb.sh")], check=False, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    deb = ROOT / "dist" / f"mkagentbox_{VERSION}_all.deb"
    field = lambda name: subprocess.run(["dpkg-deb", "-f", str(deb), name], capture_output=True,
                                        text=True, check=True).stdout.strip()
    assert field("Package") == "mkagentbox" and field("Version") == VERSION
    assert field("Architecture") == "all" and field("Depends") == "python3 (>= 3.11)"
    subprocess.run(["dpkg-deb", "-x", str(deb), str(tmp_path / "root")], check=True)
    app = tmp_path / "root" / "usr" / "bin" / "mkagentbox"
    assert app.stat().st_mode & 0o111
    assert app.read_bytes().startswith(b"#!/usr/bin/python3\n")
    assert (tmp_path / "root" / "usr" / "share" / "doc" / "mkagentbox" / "copyright").is_file()
    rule = (tmp_path / "root" / "etc" / "apt" / "apt.conf.d" / "51mkagentbox").read_text()
    assert 'Unattended-Upgrade::Origins-Pattern:: "site=marcschuh.github.io,origin=mkagentbox";' in rule
    conffiles = subprocess.run(["dpkg-deb", "-I", str(deb), "conffiles"], capture_output=True, text=True, check=True)
    assert conffiles.stdout.split() == ["/etc/apt/apt.conf.d/51mkagentbox"]
    assert field("Maintainer") == "Marc Schuh <65488059+MarcSchuh@users.noreply.github.com>"
    assert field("Homepage") == "https://github.com/MarcSchuh/mkagentbox"
    assert "unattended-upgrades" in field("Recommends")
    assert isolated(app, tmp_path)("--version").stdout.strip() == VERSION


def test_readme_install_block():
    """The copy-paste block in the README (the pipeline runs it after every release)."""
    text = (ROOT / "README.md").read_text()
    block = text.split("<!-- install-begin")[1].split("<!-- install-end")[0]
    code = block.split("```bash\n")[1].split("```")[0]
    # One parenthesized command: bash parses it completely before it runs, so
    # pasted lines are not taken as input of the first command; R stays out of the shell.
    assert code.startswith("( R=https://marcschuh.github.io/mkagentbox\n") and code.rstrip().endswith(")")
    subprocess.run(["bash", "-n"], input=code, text=True, check=True)
    assert "VERSION_CODENAME" in code and "Architectures: all" in code and "Signed-By:" in code


@pytest.mark.skipif(not all(map(shutil.which, ("apt-ftparchive", "gpg", "dpkg-deb"))), reason="needs apt-utils, gpg")
def test_apt_repository(tmp_path):
    """scripts/apt-repo.sh: signed suites for noble and resolute; a published
    version cannot be replaced by a different file."""
    env = {**os.environ, "GNUPGHOME": str(tmp_path / "gnupg")}
    env.pop("APT_SIGNING_KEY", None)
    (tmp_path / "gnupg").mkdir(mode=0o700)
    subprocess.run(["gpg", "--batch", "--quiet", "--passphrase", "", "--quick-gen-key", "test", "ed25519", "sign",
                    "never"], env=env, check=True, capture_output=True)
    debs = []
    for v in ("1.0.0", "1.1.0"):
        d = tmp_path / f"mkagentbox_{v}_all.deb"
        root = tmp_path / v / "DEBIAN"
        root.mkdir(parents=True)
        root.chmod(0o755)
        root.parent.chmod(0o755)
        (root / "control").write_text(f"Package: mkagentbox\nVersion: {v}\nArchitecture: all\n"
                                      "Maintainer: t <t@example.org>\nDescription: test\n")
        subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(root.parent), str(d)], check=True,
                       capture_output=True)
        debs.append(str(d))
    out = tmp_path / "site"
    script = str(ROOT / "scripts" / "apt-repo.sh")
    res = subprocess.run([script, "--no-download", str(out), *debs], check=False, env=env,
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    for dist in ("noble", "resolute"):
        release = (out / "dists" / dist / "Release").read_text()
        assert "Origin: mkagentbox\n" in release and f"Codename: {dist}\n" in release
        assert "Architectures: all\n" in release and "MD5Sum" not in release and "SHA256:" in release
        packages = (out / "dists" / dist / "main" / "binary-all" / "Packages").read_text()
        assert "Version: 1.0.0" in packages and "Version: 1.1.0" in packages
        assert "Filename: pool/main/m/mkagentbox/mkagentbox_1.1.0_all.deb" in packages
        subprocess.run(["gpg", "--batch", "--verify", str(out / "dists" / dist / "InRelease")], env=env, check=True,
                       capture_output=True)
    assert (out / "mkagentbox.asc").read_text().startswith("-----BEGIN PGP PUBLIC KEY BLOCK-----")

    # The same name with other content: refused (versions are immutable).
    out2 = tmp_path / "site2"
    other = tmp_path / "other" / "mkagentbox_1.0.0_all.deb"
    other.parent.mkdir()
    other.write_bytes(b"different")
    res = subprocess.run([script, "--no-download", str(out2), debs[0], str(other)], check=False, env=env,
                         capture_output=True, text=True)
    assert res.returncode == 1 and "immutable" in res.stderr
