"""Writes a CycloneDX 1.6 SBOM (JSON) for the released package to stdout.

The .deb ships one zipapp: mkagentbox plus the runtime dependencies from
uv.lock (ruamel.yaml). Run inside the project environment, so that versions
and licenses come from the installed distributions:

    uv run --frozen --no-dev python scripts/sbom.py > dist/mkagentbox.cdx.json

SOURCE_DATE_EPOCH sets the timestamp (reproducible output).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
# Licenses the package may bundle (SPDX ids). Anything else, or a dependency
# without license metadata, stops the SBOM and with it the release: check the
# license, then extend this list on purpose.
ALLOWED = frozenset({"MIT", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0", "ISC", "PSF-2.0"})
# Trove classifier -> SPDX id, for distributions without License-Expression.
# "BSD License" is missing on purpose: it does not say which BSD license.
SPDX = {
    "MIT License": "MIT",
    "Apache Software License": "Apache-2.0",
    "ISC License (ISCL)": "ISC",
    "Python Software Foundation License": "PSF-2.0",
}


class LicenseError(Exception):
    pass


def locked_requirements() -> list[tuple[str, str, list[str]]]:
    """(name, version, sha256 hashes) of the runtime dependencies in uv.lock."""
    text = subprocess.run(
        ["uv", "export", "--quiet", "--frozen", "--no-dev", "--no-emit-project", "--format", "requirements-txt"],  # noqa: S607 - uv from PATH
        cwd=HERE, check=True, capture_output=True, text=True).stdout
    reqs = []
    for block in re.split(r"\n(?=\S)", text):
        m = re.match(r"([A-Za-z0-9._-]+)==([^\s;\\]+)", block)
        if m:
            reqs.append((m.group(1), m.group(2), re.findall(r"--hash=sha256:([0-9a-f]{64})", block)))
    return reqs


def licenses(dist: metadata.Distribution) -> list[dict]:
    """CycloneDX licenses of dist; LicenseError unless every license is in ALLOWED."""
    name = dist.metadata["Name"]
    expr = dist.metadata.get("License-Expression")
    if expr:
        # Strict for "OR" too: every license named must be allowed.
        ids = re.findall(r"[A-Za-z0-9.+-]+", expr)
        bad = [i for i in ids if i not in ALLOWED and i not in ("AND", "OR")]
        if not ids or bad:
            raise LicenseError(f"{name}: license expression {expr!r} is not on the allowlist")
        return [{"expression": expr}]
    names = [c.split(" :: ")[-1] for c in dist.metadata.get_all("Classifier") or [] if c.startswith("License ::")]
    if not names:
        raise LicenseError(f"{name}: no License-Expression and no license classifier")
    bad = [n for n in names if SPDX.get(n) not in ALLOWED]
    if bad:
        raise LicenseError(f"{name}: license classifier {', '.join(bad)!r} is not on the allowlist")
    return [{"license": {"id": SPDX[n]}} for n in names]


def main() -> int:
    sys.path.insert(0, str(HERE / "src"))
    from mkagentbox import VERSION

    epoch = int(os.environ.get("SOURCE_DATE_EPOCH", "0")) or int(datetime.now(UTC).timestamp())
    root_ref = f"pkg:deb/mkagentbox@{VERSION}?arch=all"
    components = []
    for name, version, hashes in locked_requirements():
        dist = metadata.distribution(name)
        if dist.version != version:
            print(f"{name}: installed {dist.version}, locked {version} – run uv sync", file=sys.stderr)
            return 1
        try:
            lic = licenses(dist)
        except LicenseError as exc:
            print(f"{exc} – check the license, then extend ALLOWED in scripts/sbom.py", file=sys.stderr)
            return 1
        purl = f"pkg:pypi/{dist.metadata['Name'].lower().replace('_', '-')}@{version}"
        components.append({
            "type": "library", "bom-ref": purl, "name": dist.metadata["Name"], "version": version,
            "purl": purl, "licenses": lic,
            "description": "bundled in /usr/bin/mkagentbox (zipapp)",
            # Hashes of the files uv.lock accepts (wheel/sdist) – not of the
            # extracted files in the zipapp.
            "externalReferences": [{"type": "distribution", "url": f"https://pypi.org/project/{name}/{version}/",
                                    "hashes": [{"alg": "SHA-256", "content": h} for h in hashes]}],
        })
    bom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "serialNumber": f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, root_ref)}",
        "version": 1,
        "metadata": {
            "timestamp": datetime.fromtimestamp(epoch, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tools": {"components": [{"type": "application", "name": "mkagentbox scripts/sbom.py"}]},
            "component": {
                "type": "application", "bom-ref": root_ref, "name": "mkagentbox", "version": VERSION,
                "purl": root_ref, "licenses": [{"license": {"id": "MIT"}}],
                "description": "Debian package; needs python3 (>= 3.11) from the system",
            },
        },
        "components": components,
        "dependencies": [{"ref": root_ref, "dependsOn": [c["bom-ref"] for c in components]},
                         *({"ref": c["bom-ref"], "dependsOn": []} for c in components)],
    }
    json.dump(bom, sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
