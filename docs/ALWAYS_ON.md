# Keeping the bridge always on

This guide keeps an Android broker reachable from agents on another machine,
across closed sessions, crashes and reboots. Names in angle brackets are
placeholders: keep your real hosts, addresses and device names in a private
note, never in this repository.

## Topology options

### Option A: Direct `autossh` + `Termux:Boot` (recommended)

```
Android (Termux)                        <agent-host>
broker 127.0.0.1:8766  <-autossh -R-    127.0.0.1:18767
```

Agents on `<agent-host>` connect to `http://127.0.0.1:18767`. Every hop listens
on loopback only; the broker keeps its own authentication.

### Option B: Tailscale direct mesh vs SSH reverse tunnel

- **SSH reverse tunnel (`autossh`)**: works across NAT/CGNAT with no extra agent
  software on Android beyond Termux + `autossh`, and keeps the broker bound to
  `127.0.0.1:8766` on the phone and `127.0.0.1:18767` on `<agent-host>`.
- **Tailscale direct mesh**: if both Android and `<agent-host>` are on the same
  Tailscale tailnet, `autossh` can target `<agent-host>` over Tailscale's
  MagicDNS name or private `100.64.0.0/10` address for lower latency across
  Wi-Fi/cellular handoffs.
- **Intermediate `<relay-host>` (optional)**: if Android cannot reach
  `<agent-host>` directly, forward `127.0.0.1:8766` from Android to
  `<relay-host>` and run [scripts/relay-tunnel.service](../scripts/relay-tunnel.service)
  on `<relay-host>` to forward onward to `<agent-host>` on port `18767`.

## Why processes die on Android

Linux distributions inside Termux usually run under `proot` with
`--kill-on-exit`. When that proot instance exits, every process it started dies
with it, including ones started with `nohup`, `setsid` or `disown`. A broker or
tunnel launched from an agent session inside proot therefore stops as soon as
that session ends, while the other side of the tunnel keeps an open port that
answers with a reset.

Start long-lived processes from Termux itself (a Termux shell, Termux:Boot or a
tmux server started from Termux), never from inside a proot session. Check with:

```sh
grep TracerPid /proc/<pid>/status   # 0 means no proot tracer
```

### Android Doze & Phantom Process Killer mitigation

1. **Acquire a Termux wake lock**: the supervisor calls `termux-wake-lock` so
   Android does not suspend Termux when the screen turns off.
2. **Disable battery optimization**: in Android Settings -> Apps, set both
   **Termux** and **Termux:Boot** to *Unrestricted* (exempt from battery
   optimization / Doze).
3. **Disable Phantom Process Killer (Android 12+)**: from a host with ADB,
   raise the phantom process limit so Android does not kill background Termux
   worker processes:

   ```sh
   adb shell "/system/bin/device_config set_sync_disabled_for_tests persistent"
   adb shell "/system/bin/device_config put activity_manager max_phantom_processes 2147483647"
   ```

## 1. Supervisor & Termux:Boot on Android

Install dependencies in Termux:

```sh
pkg install -y python autossh tmux curl termux-api
```

Create your private tunnel config at `~/.config/android-browser-bridge/tunnel.env`
with `0600` permissions:

```sh
mkdir -p ~/.config/android-browser-bridge ~/.local/share/android-browser-bridge
cat > ~/.config/android-browser-bridge/tunnel.env <<'EOF'
REMOTE_HOST=<agent-host>
REMOTE_AGENT_PORT=18767
LOCAL_BROKER_PORT=8766
EOF
chmod 600 ~/.config/android-browser-bridge/tunnel.env
```

Install the supervisor ([scripts/termux-bridge-supervisor.sh](../scripts/termux-bridge-supervisor.sh))
and Termux:Boot entrypoint ([scripts/termux-boot-bridge.sh](../scripts/termux-boot-bridge.sh)):

```sh
cp scripts/termux-bridge-supervisor.sh ~/.local/share/android-browser-bridge/termux-bridge-supervisor.sh
chmod +x ~/.local/share/android-browser-bridge/termux-bridge-supervisor.sh

mkdir -p ~/.termux/boot
cp scripts/termux-boot-bridge.sh ~/.termux/boot/20-browser-bridge
chmod +x ~/.termux/boot/20-browser-bridge
```

What the supervisor and boot script do:

- Acquire a singleton lock via `flock` (with PID-file fallback) so repeated
  triggers never spawn duplicate supervisors.
- Call `termux-wake-lock` and wait up to 30 seconds on boot for network /
  Tailscale readiness.
- Run `termux-bridge-supervisor.sh` inside a dedicated Termux `tmux` session
  (`tmux -S ~/.browser-bridge.sock`) outside any `proot` session.
- Supervise `127.0.0.1:8766/health` with fast exponential backoff
  (`1s -> 2s -> 5s -> 10s -> 15s`).
- Maintain the reverse tunnel with `autossh` (`AUTOSSH_GATETIME=0`,
  `AUTOSSH_POLL=15`, `-M 0`, `ExitOnForwardFailure=yes`,
  `ServerAliveInterval=10`, `ServerAliveCountMax=3`), falling back to a tight
  `ssh` loop if `autossh` is unavailable.

Validate the configuration safely without starting anything:

```sh
REMOTE_HOST=<agent-host> ./scripts/termux-bridge-supervisor.sh --dry-run
```

Start it immediately in Termux without waiting for a reboot:

```sh
~/.termux/boot/20-browser-bridge
```

## 2. Server `sshd_config` tuning (stale-port cleanup)

When a phone drops off Wi-Fi or switches to cellular abruptly, the old SSH
socket can linger on `<agent-host>` (or `<relay-host>`), blocking port `18767`
and causing `ExitOnForwardFailure=yes` to reject reconnects until the dead
session times out.

Add these settings to `/etc/ssh/sshd_config` on `<agent-host>` (and `<relay-host>`
if used) and reload `sshd`:

```sshconfig
ClientAliveInterval 10
ClientAliveCountMax 3
AllowTcpForwarding remote
```

This ensures `sshd` drops dead mobile sessions and frees port `18767` within
`<= 30` seconds.

If you use an intermediate `<relay-host>`, install
[scripts/relay-tunnel.service](../scripts/relay-tunnel.service) as a hardened
systemd unit using `autossh` (`AUTOSSH_GATETIME=0`, `Restart=always`,
`RestartSec=5`).

## 3. Quick 1-command health checks

```sh
curl -fsS http://127.0.0.1:8766/health    # on Android (local broker)
curl -fsS http://127.0.0.1:18767/health   # on <agent-host> (forwarded tunnel)
```

Both return `{"ok":true,...}`. On Android, attach to the supervisor tmux
session anytime with:

```sh
tmux -S ~/.browser-bridge.sock attach -t browser-bridge
```

## Keeping this repository public-safe

`test_public_hygiene.py` rejects public IP addresses, personal email
addresses, private keys and bridge credentials in tracked files. Put your own
host, device and person names in an untracked `.private-names` file (one per
line) to reject them too, and enable the hook once per clone:

```sh
git config core.hooksPath .githooks
```
