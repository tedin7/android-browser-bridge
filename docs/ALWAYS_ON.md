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

### Android Doze, Cached Apps Freezer & Phantom Process Killer (Android 12–16)

1. **Acquire a Termux wake lock**: the supervisor calls `termux-wake-lock` so
   Android does not suspend Termux when the screen turns off.
2. **Disable battery optimization**: in Android Settings -> Apps, set both
   **Termux** and **Termux:Boot** to *Unrestricted* (exempt from battery
   optimization / Doze). You can also whitelist via ADB:

   ```sh
   adb shell dumpsys deviceidle whitelist +com.termux +com.termux.boot +net.arvos.browserbridge.companion
   adb shell appops set com.termux ACCESS_RESTRICTED_SETTINGS allow
   adb shell appops set com.termux.boot ACCESS_RESTRICTED_SETTINGS allow
   ```

3. **Disable Cached Apps Freezer & Phantom Process Killer (Android 14–16)**:
   Android's Cached Apps Freezer (`cgroup.freeze`) severs background TCP
   sockets without closing them cleanly. Disable both via ADB:

   ```sh
   adb shell device_config set_sync_disabled_for_tests persistent
   adb shell device_config put activity_manager_native_boot use_freezer false
   adb shell settings put global settings_enable_monitor_phantom_procs false
   adb shell device_config put activity_manager max_phantom_processes 2147483647
   ```

4. **Optional `termux-services` (`runit`) alternative**: if you prefer `runit`
   supervision over `tmux` + `Termux:Boot`, install `termux-services` (`pkg install termux-services`) and wrap `termux-bridge-supervisor.sh` as a `$PREFIX/var/service/browser-bridge/run` service.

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
  `AUTOSSH_POLL=10`, `-M 0`, `ExitOnForwardFailure=yes`, `IdentitiesOnly=yes`,
  `ControlMaster=no`, `ControlPath=none`, `ServerAliveInterval=3`,
  `ServerAliveCountMax=2`, `ConnectTimeout=5`), falling back to a tight `ssh`
  loop if `autossh` is unavailable.
- Optionally forward to a remote Unix Domain Socket (`REMOTE_UDS_PATH=/run/bridge-tunnels/android-bridge.sock`)
  instead of a TCP port for ~10 ms rebinds and zero stale-port lockouts.
- Watch `ip monitor address route` (`ENABLE_ROUTE_WATCH=1`) to debounce
  Wi-Fi/cellular handoffs by 1s and send `SIGUSR1` to `autossh` for sub-5s
  socket recycling instead of waiting for keepalive expiry.

Validate the configuration safely without starting anything:

```sh
REMOTE_HOST=<agent-host> ./scripts/termux-bridge-supervisor.sh --dry-run
```

Start it immediately in Termux without waiting for a reboot:

```sh
~/.termux/boot/20-browser-bridge
```

## 2. OpenSSH 9.2–10.x Server Hardening & Kernel TCP Tuning

When a phone drops off Wi-Fi or switches to cellular abruptly, the old SSH
socket can linger on `<agent-host>` (or `<relay-host>`), blocking port `18767`
and causing `ExitOnForwardFailure=yes` to reject reconnects until the dead
session times out.

### `/etc/ssh/sshd_config.d/99-android-tunnels.conf`

Create a dedicated drop-in on `<agent-host>` (and `<relay-host>` if used) and
reload `sshd`:

```sshconfig
# Preemptive Unix Domain Socket forwarding (~10 ms rebind, zero stale TCP ports)
AllowStreamLocalForwarding remote
StreamLocalBindUnlink yes
StreamLocalBindMask 0117

# Also allow loopback TCP forwarding when REMOTE_UDS_PATH is unset
AllowTcpForwarding remote

# Critical on OpenSSH 9.2+: prevent sshd from killing idle `-N -R` listeners
UnusedConnectionTimeout none
ChannelTimeout none

# OpenSSH 9.8+: avoid temporary IP bans during rapid mobile reconnects
PerSourcePenalties authfail:5s noauth:1s grace-exceeded:10s min:30s max:2m

# Fast dead-peer detection (<= 15s)
ClientAliveInterval 5
ClientAliveCountMax 3
```

### Linux Kernel TCP Tuning (`/etc/sysctl.d/99-tunnel-tcp.conf`)

Reduce the kernel retransmission timeout so half-open TCP sockets fail fast:

```ini
net.ipv4.tcp_retries2 = 5
```

Apply with `sudo sysctl --system`.

If you use an intermediate `<relay-host>`, install
[scripts/relay-tunnel.service](../scripts/relay-tunnel.service) as a hardened
systemd unit using `autossh` (`AUTOSSH_GATETIME=0`, `AUTOSSH_POLL=10`,
`Restart=always`, `RestartSec=2`).

## 3. Dual-Path Failover & Zero-Downtime Cutover

For sub-5s failover across Wi-Fi/cellular drops or planned maintenance without
`VpnService` slot conflicts on Android:

1. **Primary path (SSH UDS)**: `termux-bridge-supervisor.sh` with
   `REMOTE_UDS_PATH=/run/bridge-tunnels/android-bridge.sock`.
2. **Backup path (Termux userspace `tailscaled`)**: run `tailscaled` in
   userspace mode (`--tun=userspace-networking`) and expose the local broker
   with `tailscale serve --bg --tcp 8766 127.0.0.1:8766` (no Android
   `VpnService` slot required).
3. **HAProxy L7 health-checked front-end** on `<agent-host>`: probe `GET /healthz`
   with `check inter 2s fall 2 rise 1`, mark the Tailscale path as `backup`, and
   use HAProxy runtime `set server <backend>/<slot> state drain` for
   zero-downtime cutovers.

```haproxy
backend android_bridge
  mode http
  option httpchk GET /healthz
  http-check expect status 200
  server ssh_uds /run/bridge-tunnels/android-bridge.sock check inter 2s fall 2 rise 1
  server ts_backup <tailscale-host>:8766 check inter 2s fall 2 rise 1 backup
```

## 4. Quick 1-command health checks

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
