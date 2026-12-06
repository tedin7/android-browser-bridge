#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

# Termux:Boot entrypoint for Android Browser Bridge.
# Direct full-prefix shebang is used because termux-exec LD_PRELOAD is absent
# during Termux:Boot.
# Copy to ~/.termux/boot/20-browser-bridge and run: chmod +x ~/.termux/boot/20-browser-bridge
#
# Optional ~/.bashrc guard to recover automatically if Termux is reopened after
# a manual force-stop:
#   if ! tmux -S "$HOME/.browser-bridge.sock" has-session -t browser-bridge 2>/dev/null; then
#     "$HOME/.termux/boot/20-browser-bridge" >/dev/null 2>&1 &
#   fi

CONFIG_FILE="${BRIDGE_TUNNEL_ENV:-$HOME/.config/android-browser-bridge/tunnel.env}"
TMUX_SOCKET="${BRIDGE_TMUX_SOCKET:-$HOME/.browser-bridge.sock}"
TMUX_SESSION="${BRIDGE_TMUX_SESSION:-browser-bridge}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_SUPERVISOR="$HOME/.local/share/android-browser-bridge/termux-bridge-supervisor.sh"
if [[ -x "${SCRIPT_DIR}/termux-bridge-supervisor.sh" ]]; then
  DEFAULT_SUPERVISOR="${SCRIPT_DIR}/termux-bridge-supervisor.sh"
fi
SUPERVISOR_SCRIPT="${SUPERVISOR_SCRIPT:-$DEFAULT_SUPERVISOR}"

if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock >/dev/null 2>&1 || true
fi

if [[ -f "$CONFIG_FILE" ]]; then
  # Expect 0600 private permissions so REMOTE_HOST and ports stay local to the device.
  set -a
  # shellcheck disable=SC1090
  source "$CONFIG_FILE"
  set +a
fi

if [[ -z "${REMOTE_HOST:-}" ]]; then
  echo "Error: REMOTE_HOST is not set. Configure $CONFIG_FILE (chmod 600)." >&2
  exit 2
fi

network_ready() {
  if command -v tailscale >/dev/null 2>&1; then
    tailscale status >/dev/null 2>&1 && return 0
  fi
  if command -v ip >/dev/null 2>&1; then
    [[ -n "$(ip route show default 2>/dev/null || true)" ]] && return 0
  fi
  if command -v getent >/dev/null 2>&1; then
    getent hosts "$REMOTE_HOST" >/dev/null 2>&1 && return 0
  fi
  return 1
}

# Wait up to 30s for Wi-Fi / cellular / Tailscale readiness after Android boot.
elapsed=0
while (( elapsed < 30 )); do
  if network_ready; then
    break
  fi
  sleep 2
  elapsed=$((elapsed + 2))
done

if [[ ! -x "$SUPERVISOR_SCRIPT" ]]; then
  echo "Error: supervisor script not found or not executable: $SUPERVISOR_SCRIPT" >&2
  exit 1
fi

if ! command -v tmux >/dev/null 2>&1; then
  echo "Error: tmux is required in Termux (pkg install tmux)." >&2
  exit 1
fi

if tmux -S "$TMUX_SOCKET" has-session -t "$TMUX_SESSION" 2>/dev/null; then
  exit 0
fi

# Launch in a dedicated Termux tmux server outside any proot session.
tmux -S "$TMUX_SOCKET" new-session -d -s "$TMUX_SESSION" "$SUPERVISOR_SCRIPT"
