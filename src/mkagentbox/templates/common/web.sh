# --- browser mode: web [--port N] | stop ---------------------------------------
# One server container per setup (project folder + agent + provider), its port
# published on 127.0.0.1 only, behind a password generated once (web.secret in
# the setup folder, mode 600, never mounted; docker gets it by name, -e NAME).
# Commands other than 'web' and 'stop' behave as before while no server runs.
# The start script provides: web_attachable/web_attach (open the terminal UI in
# the running server), web_login_link and web_login_hint.
WEB_CONTAINER="mkagentbox-web-$PROJECT_HASH-$WEB_AGENT-$PROVIDER_SLUG"
WEB_SECRET_FILE="$SETUP_DIR/web.secret"
WEB_PORT_FILE="$SETUP_DIR/web.port"
# A host name per setup under .localhost (browsers resolve it to 127.0.0.1):
# both tools use fixed cookie names, and cookies are kept per host, not per
# port. Folder name for people, the project hash so that equal names differ.
WEB_HOST="$(basename -- "$SCRIPT_DIR" | tr '[:upper:]' '[:lower:]' | tr -cs 'a-z0-9' '-' \
  | cut -c1-30 | sed 's/^-*//; s/-*$//')"
WEB_HOST="${WEB_HOST:+$WEB_HOST-}$WEB_AGENT-$PROVIDER_SLUG-$(printf '%s' "$PROJECT_HASH" | cut -c1-6).localhost"
WEB=0               # 1: 'web' was asked for and no server runs yet: start one
WEB_PORT_ARG=""     # web --port N
WEB_PORT=""         # the published host port
# shellcheck disable=SC2034  # read by Hermes' web_login_hint
WEB_SECRET_NEW=0    # 1: web.secret was created by this call
REBUILD=0           # set by --rebuild (OpenCode)
# docker exec into the server: -t only with a terminal.
WEB_EXEC_FLAGS=(-i)
if [ -t 0 ]; then WEB_EXEC_FLAGS+=(-t); fi

web_running() {
  [ "$("$ENGINE" container inspect -f '{{.State.Running}}' "$WEB_CONTAINER" 2>/dev/null || true)" = "true" ]
}

# web_load_secret [create]: sets WEB_PASSWORD from web.secret. With 'create' a
# missing file is generated (48 hex digits); without it (the server already
# runs with the password) a missing file is an error.
web_load_secret() {
  local tmp
  [ -L "$WEB_SECRET_FILE" ] && die "$WEB_SECRET_FILE is a symlink – not reading through it. Remove it and start again."
  if [ ! -s "$WEB_SECRET_FILE" ]; then
    [ "${1:-}" = "create" ] \
      || die "$WEB_SECRET_FILE is gone – restart the server: ./$(basename -- "$0") stop, then web"
    # Written to a private file first, then moved: never readable for others.
    tmp="$WEB_SECRET_FILE.$$"
    rm -f -- "$tmp"
    (umask 077; { od -An -N24 -tx1 /dev/urandom | tr -d ' \n'; echo; } > "$tmp")
    mv -f -- "$tmp" "$WEB_SECRET_FILE"
    # shellcheck disable=SC2034  # read by Hermes' web_login_hint
    WEB_SECRET_NEW=1
  fi
  chmod 600 "$WEB_SECRET_FILE"
  WEB_PASSWORD="$(tr -d '\n' < "$WEB_SECRET_FILE")"
  [[ "$WEB_PASSWORD" =~ ^[A-Za-z0-9._-]{16,}$ ]] \
    || die "$WEB_SECRET_FILE must hold at least 16 letters or digits – delete it and start again."
}

# The host port docker published for the server ("" if none).
web_port() {
  "$ENGINE" port "$WEB_CONTAINER" "$WEB_CONTAINER_PORT/tcp" 2>/dev/null \
    | sed -n 's/^127\.0\.0\.1:\([0-9][0-9]*\)$/\1/p' | head -n 1 || true
}

# web_parse "$@": the arguments after 'web'.
web_parse() {
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --port) [ "$#" -ge 2 ] || die "--port needs a number."; WEB_PORT_ARG="$2"; shift 2 ;;
      --port=*) WEB_PORT_ARG="${1#--port=}"; shift ;;
      *) die "unknown option for web: $1 (usage: ./$(basename -- "$0") web [--port N])" ;;
    esac
  done
  if [ -n "$WEB_PORT_ARG" ] && ! web_valid_port "$WEB_PORT_ARG"; then
    die "--port must be a port number (1-65535)."
  fi
}

web_valid_port() {
  [[ "$1" =~ ^[0-9]{1,5}$ ]] && [ "$1" -ge 1 ] && [ "$1" -le 65535 ]
}

# web_dispatch "$@" (--rebuild already taken off): 'stop', 'web' while the
# server runs, and commands that open in the running server end the script
# here. Otherwise it returns; WEB=1 then means: build the image, start a server.
web_dispatch() {
  case "${1:-}" in
    stop)
      [ "$#" -eq 1 ] || die "usage: ./$(basename -- "$0") stop"
      web_stop
      exit 0 ;;
    web)
      shift
      web_parse "$@"
      WEB=1
      web_running || return 0
      [ "$REBUILD" = "0" ] || die "the browser server runs – stop it first: ./$(basename -- "$0") stop"
      if [ -n "$WEB_PORT_ARG" ] && [ "$WEB_PORT_ARG" != "$(web_port)" ]; then
        die "the browser server already runs on port $(web_port) – stop it first: ./$(basename -- "$0") stop"
      fi
      web_load_secret
      web_show
      exit 0 ;;
  esac
  if web_running && web_attachable "$@"; then
    [ "$REBUILD" = "0" ] || die "the browser server runs with the current image – stop it first: ./$(basename -- "$0") stop"
    web_attach "$@"
  fi
}

# Stops gracefully (the agent may be writing its session database), then
# removes the container; also cleans up a crashed one.
web_stop() {
  if "$ENGINE" container inspect "$WEB_CONTAINER" >/dev/null 2>&1; then
    "$ENGINE" stop -t 10 "$WEB_CONTAINER" >/dev/null 2>&1 || true
    "$ENGINE" rm -f "$WEB_CONTAINER" >/dev/null
    echo "==> Browser server of this setup stopped."
  else
    echo "==> No browser server running for this setup."
  fi
}

# web_run <docker run arguments: flags, image, command>: starts the server
# detached and waits until it answers. Port: --port N, else the one used last
# time (web.port), else (or when that one is taken) a free one docker picks.
web_run() {
  local port="$WEB_PORT_ARG" err
  if [ -z "$port" ] && [ -f "$WEB_PORT_FILE" ] && [ ! -L "$WEB_PORT_FILE" ]; then
    port="$(tr -d ' \n' < "$WEB_PORT_FILE")"
    web_valid_port "$port" || port=""
  fi
  # A stopped leftover (crashed server) would block the name.
  "$ENGINE" rm -f "$WEB_CONTAINER" >/dev/null 2>&1 || true
  set -- -d --name "$WEB_CONTAINER" --label "mkagentbox.web=$WEB_HOST" --label "mkagentbox.setup=$SETUP_DIR" "$@"
  if ! err="$("$ENGINE" run -p "127.0.0.1:$port:$WEB_CONTAINER_PORT" "$@" 2>&1 >/dev/null)"; then
    "$ENGINE" rm -f "$WEB_CONTAINER" >/dev/null 2>&1 || true
    case "$err" in
      *"already allocated"*|*"already in use"*)
        [ -z "$WEB_PORT_ARG" ] || die "port $port is taken – pick another one: ./$(basename -- "$0") web --port N"
        echo "! Port $port is taken – picking a free one." >&2
        if ! err="$("$ENGINE" run -p "127.0.0.1::$WEB_CONTAINER_PORT" "$@" 2>&1 >/dev/null)"; then
          "$ENGINE" rm -f "$WEB_CONTAINER" >/dev/null 2>&1 || true
          printf '%s\n' "$err" >&2
          die "could not start the browser server."
        fi ;;
      *)
        printf '%s\n' "$err" >&2
        die "could not start the browser server." ;;
    esac
  fi
  WEB_PORT="$(web_port)"
  [ -n "$WEB_PORT" ] || web_died
  rm -f -- "$WEB_PORT_FILE"
  printf '%s\n' "$WEB_PORT" > "$WEB_PORT_FILE"
  web_wait
}

web_died() {
  "$ENGINE" logs --tail 20 "$WEB_CONTAINER" >&2 2>&1 || true
  die "the browser server stopped – its log is above (all of it: $ENGINE logs $WEB_CONTAINER)."
}

# Waits until the server answers HTTP (up to a minute); stops with its log if
# the container ends meanwhile. Without curl it only checks the container.
web_wait() {
  local i=0
  while [ "$i" -lt 120 ]; do
    web_running || web_died
    if command -v curl >/dev/null 2>&1; then
      curl -q -s -o /dev/null --noproxy '*' --max-time 1 "http://127.0.0.1:$WEB_PORT/" && return 0
    elif [ "$i" -ge 4 ]; then
      return 0
    fi
    sleep 0.5
    i=$((i + 1))
  done
  echo "! The browser server does not answer yet – see: $ENGINE logs $WEB_CONTAINER" >&2
}

# Prints the address and how to log in (web_login_link, else web_login_hint).
web_show() {
  local link
  [ -n "$WEB_PORT" ] || WEB_PORT="$(web_port)"
  [ -n "$WEB_PORT" ] || die "the browser server has no published port (started by an older version?) – restart it: ./$(basename -- "$0") stop, then web"
  link="$(web_login_link || true)"
  echo "==> Browser UI of this setup: http://$WEB_HOST:$WEB_PORT/"
  if [ -n "$link" ]; then
    echo "    Log in (one-time link, valid for 5 minutes): $link"
  else
    echo "    $(web_login_hint)"
  fi
  echo "    Port on 127.0.0.1 only, password required. A new login link: ./$(basename -- "$0") web"
  echo "    Terminal on the same server: ./$(basename -- "$0") · Stop: ./$(basename -- "$0") stop"
  echo "    (Browser cannot resolve $WEB_HOST? Use 127.0.0.1 instead.)"
}
