"""scripts/sbom.py: licenses outside the allowlist stop the SBOM (and the release)."""

import importlib.util
import json
import shutil
from email.message import Message
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("sbom", ROOT / "scripts" / "sbom.py")
assert _spec and _spec.loader
sbom = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sbom)


class Dist:
    """Just the metadata of an installed distribution."""

    def __init__(self, name="dep", version="1.0", expression=None, classifiers=()):
        self.version = version
        self.metadata = Message()
        self.metadata["Name"] = name
        if expression:
            self.metadata["License-Expression"] = expression
        for c in classifiers:
            self.metadata["Classifier"] = c


@pytest.mark.parametrize("expression", ["MIT", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0", "ISC", "PSF-2.0",
                                        "MIT OR Apache-2.0", "(Apache-2.0 AND BSD-3-Clause)"])
def test_allowed_license_expression(expression):
    assert sbom.licenses(Dist(expression=expression)) == [{"expression": expression}]


def test_allowed_classifiers_map_to_spdx_ids():
    dist = Dist(classifiers=["Programming Language :: Python", "License :: OSI Approved :: MIT License",
                             "License :: OSI Approved :: Apache Software License"])
    assert sbom.licenses(dist) == [{"license": {"id": "MIT"}}, {"license": {"id": "Apache-2.0"}}]


@pytest.mark.parametrize("dist", [
    Dist(expression="GPL-3.0-only"),
    Dist(expression="MIT OR GPL-2.0-or-later"),            # every license named must be allowed
    Dist(expression="Apache-2.0 WITH LLVM-exception"),
    Dist(expression="LicenseRef-Proprietary"),
    Dist(classifiers=["License :: OSI Approved :: GNU General Public License v3 (GPLv3)"]),
    Dist(classifiers=["License :: OSI Approved :: MIT License", "License :: Other/Proprietary License"]),
    Dist(classifiers=["License :: OSI Approved :: BSD License"]),   # which BSD license?
    Dist(classifiers=["Programming Language :: Python"]),          # no license at all
], ids=["gpl", "or-gpl", "with-exception", "licenseref", "gpl-classifier", "one-of-two", "bsd-unspecified",
        "none"])
def test_other_licenses_are_refused(dist):
    with pytest.raises(sbom.LicenseError, match="^dep: "):
        sbom.licenses(dist)


def test_main_fails_and_writes_no_sbom(monkeypatch, capsys):
    monkeypatch.setattr(sbom, "locked_requirements", lambda: [("dep", "1.0", [])])
    monkeypatch.setattr(sbom.metadata, "distribution", lambda name: Dist(expression="AGPL-3.0-only"))
    assert sbom.main() == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert "dep: license expression 'AGPL-3.0-only' is not on the allowlist" in err and "ALLOWED" in err


@pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv (reads uv.lock)")
def test_sbom_of_the_locked_runtime_dependencies(capsys):
    assert sbom.main() == 0
    bom = json.loads(capsys.readouterr().out)
    assert bom["components"] and all(c["licenses"] for c in bom["components"])
