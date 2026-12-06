#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

LOCAL_BROKER_PORT="${LOCAL_BROKER_PORT:-8766}"
REMOTE_AGENT_PORT="${REMOTE_AGENT_PORT:-18767}"
REMOTE_UDS_PATH="${REMOTE_UDS_PATH:-}"
REMOTE_HOST="${REMOTE_HOST:-}"
BRIDGE_PYZ="${BRIDGE_PYZ:-$HOME/.local/share/android-browser-bridge/android-browser-mcp.pyz}"
BRIDGE_STATE_DIR="${BRIDGE_STATE_DIR:-$HOME/.local/state/android-browser-bridge}"
PROOT_DISTRO="${PROOT_DISTRO:-}"
SSH_ALIVE_INTERVAL="${SSH_ALIVE_INTERVAL:-3}"
SSH_ALIVE_COUNT="${SSH_ALIVE_COUNT:-2}"
SSH_CONNECT_TIMEOUT="${SSH_CONNECT_TIMEOUT:-5}"
AUTOSSH_POLL="${AUTOSSH_POLL:-10}"
ENABLE_ROUTE_WATCH="${ENABLE_ROUTE_WATCH:-1}"
HEALTH_URL="http://127.0.0.1:${LOCAL_BROKER_PORT}/health"

DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: termux-bridge-supervisor.sh [--check | --dry-run] [--help]

Supervises the local Browser Bridge broker on 127.0.0.1:LOCAL_BROKER_PORT and
maintains an autossh reverse tunnel to REMOTE_HOST (TCP loopback port or UDS).

Required environment variables:
  REMOTE_HOST          SSH destination host or alias (e.g. <agent-host>)

Optional environment variables:
  LOCAL_BROKER_PORT    Local broker port (default: 8766)
  REMOTE_AGENT_PORT    Remote forwarded loopback port (default: 18767)
  REMOTE_UDS_PATH      Remote Unix domain socket path; when set, replaces TCP -R
  BRIDGE_PYZ           Path to android-browser-mcp.pyz
  BRIDGE_STATE_DIR     State/log/lock directory
  PROOT_DISTRO         Optional proot-distro name; if empty, runs Termux python3
  SSH_ALIVE_INTERVAL   SSH ServerAliveInterval in seconds (default: 3)
  SSH_ALIVE_COUNT      SSH ServerAliveCountMax (default: 2)
  SSH_CONNECT_TIMEOUT  SSH ConnectTimeout in seconds (default: 5)
  AUTOSSH_POLL         autossh poll interval in seconds (default: 10)
  ENABLE_ROUTE_WATCH   1 to watch `ip monitor address route` for instant USR1 reconnect (default: 1)
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --check|--dry-run)
      DRY_RUN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

validate_port() {
  local name="$1"
  local value="$2"
  if [[ ! "$value" =~ ^[0-9]+$ ]] || (( value < 1 || value > 65535 )); then
    echo "Invalid $name: '$value' (must be 1..65535)" >&2
    exit 2
  fi
}

validate_positive_int() {
  local name="$1"
  local value="$2"
  if [[ ! "$value" =~ ^[0-9]+$ ]] || (( value < 1 )); then
    echo "Invalid $name: '$value' (must be >= 1)" >&2
    exit 2
  fi
}

if [[ -z "${REMOTE_HOST}" ]]; then
  echo "Error: REMOTE_HOST is required (e.g. export REMOTE_HOST=<agent-host>)." >&2
  usage >&2
  exit 2
fi

validate_port "LOCAL_BROKER_PORT" "$LOCAL_BROKER_PORT"
validate_port "REMOTE_AGENT_PORT" "$REMOTE_AGENT_PORT"
validate_positive_int "SSH_ALIVE_INTERVAL" "$SSH_ALIVE_INTERVAL"
validate_positive_int "SSH_ALIVE_COUNT" "$SSH_ALIVE_COUNT"
validate_positive_int "SSH_CONNECT_TIMEOUT" "$SSH_CONNECT_TIMEOUT"
validate_positive_int "AUTOSSH_POLL" "$AUTOSSH_POLL"

if [[ -n "$PROOT_DISTRO" ]]; then
  BROKER_CMD=(proot-distro login "$PROOT_DISTRO" -- python3 "$BRIDGE_PYZ" --broker-only --local --port "$LOCAL_BROKER_PORT" --state-dir "$BRIDGE_STATE_DIR")
else
  BROKER_CMD=(python3 "$BRIDGE_PYZ" --broker-only --local --port "$LOCAL_BROKER_PORT" --state-dir "$BRIDGE_STATE_DIR")
fi

if [[ -n "$REMOTE_UDS_PATH" ]]; then
  FORWARD_SPEC="${REMOTE_UDS_PATH}:127.0.0.1:${LOCAL_BROKER_PORT}"
else
  FORWARD_SPEC="127.0.0.1:${REMOTE_AGENT_PORT}:127.0.0.1:${LOCAL_BROKER_PORT}"
fi

SSH_OPTS=(
  -N -T
  -o BatchMode=yes
  -o ExitOnForwardFailure=yes
  -o IdentitiesOnly=yes
  -o ControlMaster=no
  -o ControlPath=none
  -o "ServerAliveInterval=${SSH_ALIVE_INTERVAL}"
  -o "ServerAliveCountMax=${SSH_ALIVE_COUNT}"
  -o "ConnectTimeout=${SSH_CONNECT_TIMEOUT}"
  -o TCPKeepAlive=yes
  -R "${FORWARD_SPEC}"
  "${REMOTE_HOST}"
)

AUTOSSH_CMD=(autossh -M 0 "${SSH_OPTS[@]}")
SSH_FALLBACK_CMD=(ssh "${SSH_OPTS[@]}")

if (( DRY_RUN )); then
  echo "DRY-RUN: configuration valid"
  echo "  LOCAL_BROKER_PORT=$LOCAL_BROKER_PORT"
  echo "  REMOTE_AGENT_PORT=$REMOTE_AGENT_PORT"
  echo "  REMOTE_UDS_PATH=${REMOTE_UDS_PATH:-<none>}"
  echo "  REMOTE_HOST=$REMOTE_HOST"
  echo "  BRIDGE_PYZ=$BRIDGE_PYZ"
  echo "  BRIDGE_STATE_DIR=$BRIDGE_STATE_DIR"
  echo "  PROOT_DISTRO=${PROOT_DISTRO:-<none>}"
  echo "  ENABLE_ROUTE_WATCH=$ENABLE_ROUTE_WATCH"
  printf '  BROKER_CMD:'
  printf ' %q' "${BROKER_CMD[@]}"
  printf '\n'
  printf '  AUTOSSH_ENV: AUTOSSH_GATETIME=0 AUTOSSH_POLL=%s\n' "$AUTOSSH_POLL"
  printf '  AUTOSSH_CMD:'
  printf ' %q' "${AUTOSSH_CMD[@]}"
  printf '\n'
  exit 0
fi

mkdir -p "$BRIDGE_STATE_DIR"
LOCK_FILE="${BRIDGE_STATE_DIR}/supervisor.lock"
PID_FILE="${BRIDGE_STATE_DIR}/supervisor.pid"
BROKER_LOG="${BRIDGE_STATE_DIR}/broker.log"
TUNNEL_LOG="${BRIDGE_STATE_DIR}/tunnel.log"

acquire_lock() {
  if command -v flock >/dev/null 2>&1; then
    exec 9>"$LOCK_FILE"
    if ! flock -n 9; then
      echo "Another supervisor instance is already running (lock: $LOCK_FILE)." >&2
      exit 0
    fi
    echo "$$" >"$PID_FILE"
  else
    if [[ -f "$PID_FILE" ]]; then
      local existing_pid
      existing_pid="$(cat "$PID_FILE" 2>/dev/null || true)"
      if [[ -n "$existing_pid" ]] && kill -0 "$existing_pid" 2>/dev/null; then
        echo "Another supervisor instance is already running (pid: $existing_pid)." >&2
        exit 0
      fi
    fi
    echo "$$" >"$PID_FILE"
  fi
}

BROKER_PID=""
TUNNEL_PID=""
ROUTE_WATCH_PID=""

stop_route_watcher() {
  if [[ -n "$ROUTE_WATCH_PID" ]] && kill -0 "$ROUTE_WATCH_PID" 2>/dev/null; then
    kill "$ROUTE_WATCH_PID" 2>/dev/null || true
    wait "$ROUTE_WATCH_PID" 2>/dev/null || true
  fi
  ROUTE_WATCH_PID=""
}

start_route_watcher() {
  local target_pid="$1"
  stop_route_watcher
  if [[ "$ENABLE_ROUTE_WATCH" == "0" ]] || ! command -v ip >/dev/null 2>&1; then
    return 0
  fi
  (
    local last_trigger=0
    local now
    while IFS= read -r _line; do
      now="$(date +%s)"
      if (( now - last_trigger >= 1 )); then
        last_trigger="$now"
        sleep 1
        if kill -0 "$target_pid" 2>/dev/null; then
          log "Network route/address change detected; signaling autossh (USR1) for instant reconnect"
          kill -USR1 "$target_pid" 2>/dev/null || true
        else
          break
        fi
      fi
    done < <(ip monitor address route 2>/dev/null)
  ) &
  ROUTE_WATCH_PID=$!
}

cleanup() {
  stop_route_watcher
  if [[ -n "$TUNNEL_PID" ]] && kill -0 "$TUNNEL_PID" 2>/dev/null; then
    kill "$TUNNEL_PID" 2>/dev/null || true
  fi
  if [[ -n "$BROKER_PID" ]] && kill -0 "$BROKER_PID" 2>/dev/null; then
    kill "$BROKER_PID" 2>/dev/null || true
  fi
  rm -f "$PID_FILE" 2>/dev/null || true
  if command -v termux-wake-unlock >/dev/null 2>&1; then
    termux-wake-unlock >/dev/null 2>&1 || true
  fi
}

next_backoff() {
  local current="$1"
  case "$current" in
    0|1) echo 2 ;;
    2) echo 5 ;;
    5) echo 10 ;;
    *) echo 15 ;;
  esac
}

broker_healthy() {
  curl -fsS --max-time 3 "$HEALTH_URL" >/dev/null 2>&1
}

acquire_lock
trap cleanup EXIT INT TERM

if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock >/dev/null 2>&1 || true
fi

export AUTOSSH_GATETIME=0
export AUTOSSH_POLL

broker_backoff=1
tunnel_backoff=1
use_autossh=0
if command -v autossh >/dev/null 2>&1; then
  use_autossh=1
fi

log() {
  printf '%s [supervisor] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"
}

while true; do
  if ! broker_healthy; then
    if [[ -z "$BROKER_PID" ]] || ! kill -0 "$BROKER_PID" 2>/dev/null; then
      if [[ ! -f "$BRIDGE_PYZ" ]]; then
        log "Broker archive not found at $BRIDGE_PYZ; retrying in ${broker_backoff}s"
        sleep "$broker_backoff"
        broker_backoff="$(next_backoff "$broker_backoff")"
        continue
      fi
      log "Starting local broker on 127.0.0.1:${LOCAL_BROKER_PORT}"
      "${BROKER_CMD[@]}" >>"$BROKER_LOG" 2>&1 &
      BROKER_PID=$!
      sleep "$broker_backoff"
      if broker_healthy; then
        broker_backoff=1
      else
        broker_backoff="$(next_backoff "$broker_backoff")"
      fi
    fi
  else
    broker_backoff=1
  fi

  if [[ -z "$TUNNEL_PID" ]] || ! kill -0 "$TUNNEL_PID" 2>/dev/null; then
    stop_route_watcher
    if (( use_autossh )); then
      log "Starting autossh reverse tunnel ${FORWARD_SPEC} via ${REMOTE_HOST}"
      "${AUTOSSH_CMD[@]}" >>"$TUNNEL_LOG" 2>&1 &
      TUNNEL_PID=$!
      start_route_watcher "$TUNNEL_PID"
      tunnel_backoff=1
    else
      log "autossh not found; starting ssh fallback reverse tunnel ${FORWARD_SPEC} via ${REMOTE_HOST}"
      "${SSH_FALLBACK_CMD[@]}" >>"$TUNNEL_LOG" 2>&1 &
      TUNNEL_PID=$!
      sleep "$tunnel_backoff"
      if kill -0 "$TUNNEL_PID" 2>/dev/null; then
        tunnel_backoff=1
      else
        tunnel_backoff="$(next_backoff "$tunnel_backoff")"
      fi
    fi
  fi

  sleep 5
done
