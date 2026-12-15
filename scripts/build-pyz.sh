#!/usr/bin/env bash
# Builds dist/mkagentbox.pyz: ONE executable file (Python zipapp) with the
# generator, its templates and ruamel.yaml inside. The .deb ships exactly this
# file as /usr/bin/mkagentbox (scripts/build-deb.sh); it also runs on its own:
#   ./scripts/build-pyz.sh          -> dist/mkagentbox.pyz
#   python3 mkagentbox.pyz --help   (anywhere with python3 >= 3.11)
# INTERPRETER=/usr/bin/python3 sets the shebang (default: /usr/bin/env python3).
#
# Build host needs uv (installs ruamel.yaml exactly as pinned and hashed in uv.lock).
set -euo pipefail
umask 022

here="$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
out="${OUT:-$here/dist/mkagentbox.pyz}"
interpreter="${INTERPRETER:-/usr/bin/env python3}"
stage="$(mktemp -d)"
trap 'rm -rf "$stage" "$stage.req"' EXIT

command -v uv >/dev/null 2>&1 || { echo "Error: the build needs uv (https://docs.astral.sh/uv/)." >&2; exit 1; }

version="$(cd "$here" && uv run --quiet --frozen --no-dev python -c 'from mkagentbox import VERSION; print(VERSION)')"
ruamel="$(cd "$here" && uv run --quiet --frozen --no-dev python -c 'import ruamel.yaml; print(ruamel.yaml.__version__)')"

echo "==> Staging mkagentbox $version + ruamel.yaml $ruamel"
cp -R "$here/src/mkagentbox" "$stage/"
# Pure-Python ruamel.yaml only: its optional C extensions cannot be imported
# from a zip, and it falls back to pure Python without them.
# uv.lock pins version and hashes; --require-hashes rejects anything else.
(cd "$here" && uv export --quiet --frozen --no-dev --no-emit-project --format requirements-txt) > "$stage.req"
uv pip install --quiet --no-deps --no-compile --require-hashes --target "$stage" -r "$stage.req"
rm -f "$stage.req"
find "$stage" \( -name __pycache__ -o -name '*.pyc' -o -name '*.so' \) -prune -exec rm -rf {} +
rm -rf "${stage:?}"/bin

# Entry point with a clear message on too-old Pythons (instead of a SyntaxError).
cat > "$stage/__main__.py" <<'PY'
import sys
if sys.version_info < (3, 11):
    sys.exit(f"mkagentbox needs Python 3.11 or newer (found {sys.version.split()[0]}).")
from mkagentbox.cli import main
sys.exit(main())
PY

mkdir -p "$(dirname "$out")"
# Fixed timestamps -> byte-identical output for identical inputs.
find "$stage" -exec touch -h -d '2020-01-01 00:00:00' {} +
python3 - "$stage" "$out" "$interpreter" <<'PY'
import sys, zipapp
zipapp.create_archive(sys.argv[1], sys.argv[2], interpreter=sys.argv[3], compressed=True)
PY
chmod 755 "$out"
echo "✓ $out ($(du -h "$out" | cut -f1), sha256 $(sha256sum "$out" | cut -c1-16)…)"
