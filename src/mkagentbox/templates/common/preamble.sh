die() { echo "Error: $*" >&2; exit 1; }
# 12-hex-digit SHA-1 of stdin (sha1sum on Linux, shasum on macOS).
hash12() { if command -v sha1sum >/dev/null 2>&1; then sha1sum; else shasum -a 1; fi | cut -c1-12; }
# The container engine (one place, to allow Podman later).
ENGINE=docker
# Names this project's containers and volumes – changing it loses their state.
PROJECT_HASH="$(printf '%s' "$SCRIPT_DIR" | hash12)"

# Auto-update (MKAGENTBOX_AUTO_UPDATE=0 turns it off): `mkagentbox autoupdate`
# regenerates this setup when a newer mkagentbox is installed and reloads the
# model list once a day. If it rewrote this file, the new version is started.
# One compound command: bash reads it completely before running it.
if [ "${MKAGENTBOX_AUTO_UPDATE:-1}" != "0" ] && [ -z "${MKAGENTBOX_UPDATED:-}" ] \
    && command -v mkagentbox >/dev/null 2>&1; then
  SELF="$SCRIPT_DIR/$(basename -- "${BASH_SOURCE[0]}")"
  if mkagentbox autoupdate "$SELF" 2>/dev/null; then
    export MKAGENTBOX_UPDATED=1
    exec "$BASH" "$SELF" "$@"
  fi
fi

# After the auto-update: an outdated setup shows the help of the new version.
case "${1:-}" in
  -h|--help) awk 'NR > 2 && /^#/ { sub(/^# ?/, ""); print; next } NR > 2 { exit }' "${BASH_SOURCE[0]}"; exit 0 ;;
esac
