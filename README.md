# Android Browser Bridge

[Italiano](README.it.md) · [English Quickstart](docs/QUICKSTART.en.md) · [Privacy](PRIVACY.md) · [Release Notes](RELEASE_NOTES.md)

**Control real Firefox for Android from Linux MCP agents (Claude Code, Codex, OpenCode) over direct outbound HTTPS—no ADB, no root, no mandatory VPN, and no cloud relay.**

Every user runs their own lightweight Python broker on their own Linux machine and pairs their own browser with an explicit single-use consent code (`BB1.…`). Traffic moves directly between Firefox on Android and your chosen Linux endpoint(s). Multiple independent servers can connect to the same Firefox simultaneously, each with its own pairing card, status indicator, per-server pause, and revoke control.

![Browser Bridge connection interface](docs/images/connections-desktop.png)

*Actual extension connection UI rendered with demo entries, not live user data. [Mobile preview](docs/images/connections-mobile.png).*

---

## Install & Mozilla AMO Status (`v1.0.6`)

* **Release & AMO status:** The `v1.0.6` extension XPI is linted (`web-ext lint` clean) and prepared for Mozilla Add-ons (AMO) signing and unlisted/listed review (see [AMO_SUBMISSION.md](docs/AMO_SUBMISSION.md)). Until the signed AMO artifact is published, standard stable Firefox for Android will not install an unsigned `.xpi`.
* **Immediate try-it paths today:**
  1. **Isolated desktop Firefox profile (fastest local test):** Run `python3 test_firefox.py` or load the built XPI into an isolated desktop Firefox profile to test the full MCP + WebExtension stack locally without touching your personal profile.
  2. **Firefox for Android Nightly / custom collection:** Install [Firefox Nightly for Android](docs/FIREFOX.md), enable developer mode in Settings → About Firefox (tap the logo 5 times), set `xpinstall.signatures.required` to `false` in `about:config`, and install `android-browser-bridge.xpi` from the [v1.0.6 release](https://github.com/tedin7/android-browser-bridge/releases/tag/v1.0.6).
  3. **Optional Android Companion (`0.2.6-experimental`):** For native Android UI interactions outside browser tabs (app launches, system dialogs, explicit URL/text/file sharing), see [companion/README.md](companion/README.md).

---

## Architecture

```mermaid
flowchart LR
    MCP["MCP Clients (stdio)<br/>Claude Code · Codex · OpenCode"] <--> BRK["Linux Broker (bridge.py)<br/>Queue · Leases · Redaction"]
    BRK <-- "Outbound HTTPS (BB1 Pairing)" --> EXT["Firefox Android WebExtension<br/>DOM · Frames · WebMCP"]
    BRK <-. "Optional Outbound HTTPS" .-> CMP["Android Companion (Kotlin)<br/>AccessibilityService · Intents"]
```

* **Outbound-only from Android:** Firefox polls your broker over HTTPS (or HTTP on a trusted LAN). No inbound ports on Android, no USB cable, and no ADB daemon.
* **Multi-server capable:** One Firefox instance supports up to 16 independent servers simultaneously via separate `BB1.…` pairing codes. If one server goes offline, the others keep working ([MULTICLIENT.md](docs/MULTICLIENT.md)).
* **Zero third-party Python dependencies:** The Linux broker runs on Python 3.10+ standard library only and packages into a single `android-browser-mcp.pyz` zipapp.

---

## How It Compares

| Approach | Target & Fidelity | Setup & Transport | Multi-Agent & Auth | Key Trade-off |
| :--- | :--- | :--- | :--- | :--- |
| **Android Browser Bridge** | Real Firefox for Android tabs, cookies, extensions, frames | Outbound HTTPS from Firefox; zero-dep Python MCP broker; no ADB | Up to 16 paired servers with explicit `BB1` consent & per-server pause/revoke | Requires Firefox (AMO signing pending; Nightly/desktop today) |
| **Mobile MCP / Appium / scrcpy-mcp** | Full Android OS screen & native apps | Requires ADB / USB or wireless debugging + UIAutomator/scrcpy host | Single ADB host session; coarse accessibility tree or screenshot coordinates | High latency, brittle coordinate taps, exposes entire device over ADB |
| **BrowserMCP / Chrome CDP bridges** | Desktop Chromium browsers | Local WebSocket / CDP port or desktop extension | Single local desktop browser; desktop-only | Does not run on real Firefox for Android |
| **Playwright MCP** | Headless/headed desktop browser automation | Node.js + browser binaries on the host | Ephemeral or managed desktop profiles | Heavy runtime, desktop-only, lacks real mobile browser state |
| **`127.0.0.1` Firefox MCP add-ons** | Local desktop Firefox | Localhost-only HTTP/WebSocket listener inside Firefox | Same-machine loopback only | Cannot be reached from a remote Linux server without custom tunnels |

---

## Quickstart

### 1. Install the Linux MCP Broker

Requires Python 3.10+ (no external packages, no root).

```sh
git clone https://github.com/tedin7/android-browser-bridge.git
cd android-browser-bridge

# Configure Codex CLI and/or Claude Code automatically:
python3 install.py --codex --claude
```

Or install and print a manual MCP server configuration for a LAN or HTTPS endpoint:

```sh
python3 install.py --listen 0.0.0.0 --url http://192.168.1.10:8766
```

You can also run the standalone `android-browser-mcp.pyz` zipapp from the [v1.0.6 release](https://github.com/tedin7/android-browser-bridge/releases/tag/v1.0.6):

```json
{
  "mcpServers": {
    "android-browser": {
      "command": "python3",
      "args": [
        "/absolute/path/android-browser-mcp.pyz",
        "--listen", "0.0.0.0",
        "--port", "8766",
        "--url", "https://your-host.example.com:8766"
      ]
    }
  }
}
```

Guides: [Claude Code](docs/CLAUDE_CODE.md) · [Codex CLI](docs/CODEX.md) · [Install with LLM prompt](docs/INSTALL_WITH_LLM.md) · [Networking & TLS](docs/NETWORKING.md) · [Always-on & systemd](docs/ALWAYS_ON.md).

### 2. Pair Firefox

1. Ask your MCP assistant to run `browser_pair` (for example `{"device": "phone"}`). It generates a single-use `BB1.…` code valid for 5 minutes.
2. In Firefox, open **Extensions → Browser Bridge → Add a connection**.
3. Paste the `BB1.…` code, give the server a label, check **I authorize this connection**, and tap **Connect this browser**.
4. Wait for **Connected**, then ask your assistant to list tabs, read a page, or run a workflow.

### 3. Token-Efficient Operations & Protocol Adapters

* **Compact DOM & deltas (`read`, `locate`, `browser_observe`):** Responses default to bounded text (2,000 chars) and top 20 actionable controls with short `ref` handles (`e1`, `e2`, …) and ref-keyed `elementsDelta` diffs so agents avoid dumping full HTML trees ([TOKEN_EFFICIENCY.md](docs/TOKEN_EFFICIENCY.md)).
* **Multi-step workflows (`browser_macro`, `browser_step`, `batch`):** Execute up to 25 ordered steps with smart dispatch/auto-recovery (`NOT_VISIBLE` menu opening, native ARIA check/select, auto-`scrollIntoView`), `webRequest` + double-rAF page settle detection, and built-in assertions in a single MCP round trip.
* **WebMCP, MCP Tasks & MCP Apps:** Supports opt-in WebMCP page tool discovery/invocation, durable polling MCP Tasks (`browser_task`) with private artifact recovery, and bundled MCP Apps task status views ([CLI_JSON.md](docs/CLI_JSON.md), [RUNTIME_1_0_ROADMAP.md](docs/RUNTIME_1_0_ROADMAP.md)).
* **Desktop responsive & layout audits:** Audit desktop and responsive layouts in an isolated Firefox profile without Playwright ([DESKTOP_AUDIT.md](docs/DESKTOP_AUDIT.md)).

---

## Core MCP Tools

| Tool | Purpose |
| :--- | :--- |
| `browser_pair` | Generate a single-use `BB1.…` pairing code (5-minute TTL) for a device name |
| `browser_devices` | List paired browsers, capabilities, and recent heartbeat status |
| `browser_command` | Run single operations (`tabs`, `open`, `navigate`, `read`, `locate`, `inspect`, `click`, `fill`, `select`, `check`, `press`, `drag`, `scroll`, `frames`, `screenshot`, `batch`, `foreground`) |
| `browser_macro` / `browser_step` | Execute multi-step workflows with preconditions, settle waits, and verification |
| `browser_observe` | Capture bounded region snapshots and ref-keyed `elementsDelta` diffs |
| `browser_task` | Submit, poll, or cancel durable background workflows |
| `browser_status` / `browser_metrics` | Check uncertain command outcomes by `commandId` and inspect aggregate latency/queue metrics |
| `browser_revoke` | Immediately invalidate a device credential and cancel queued commands |

---

## Security & Network Boundaries

* **Explicit pairing consent:** No remote client can connect without a human pasting a 5-minute single-use `BB1.…` token into the extension UI and ticking the authorization checkbox.
* **Per-server pause & global kill switch:** Pause any individual server connection from its card in the extension UI, tap **Pause all** to freeze all automation instantly, or call `browser_revoke` from Linux to invalidate tokens server-side.
* **Local credential isolation (`secret_fill`):** Sensitive secrets can be resolved locally on the Linux broker from restricted files/env vars (`0600`) and injected into form fields without exposing raw secret values in model prompts or logs.
* **No arbitrary remote JS or shell execution:** Only fixed, schema-validated browser operations execute in Firefox. The broker never logs page contents or tokens, and stores credentials with private permissions under `$XDG_STATE_HOME/android-browser-bridge`.
* **TLS & LAN bind precautions:** Default bind is `127.0.0.1` (loopback). Plain HTTP should only be used on a trusted private LAN; over the public Internet, terminate TLS directly via `--cert` / `--key` or behind a TLS reverse proxy ([NETWORKING.md](docs/NETWORKING.md)).
* **Honest caveats:**
  * **Not a per-server browser sandbox:** All paired servers share the same Firefox profile, tabs, and authenticated cookies. Do not pair untrusted servers to a browser holding sensitive sessions.
  * **Untrusted web content & prompt injection:** Web pages read by the agent are untrusted input and may contain prompt-injection payloads. Screenshots and `read` outputs can also expose sensitive on-screen data to the connected LLM.
  * **Android OS lifecycle:** Android may suspend Firefox when backgrounded or screen-locked; 24/7 unattended uptime is not guaranteed. Closed shadow roots and privileged `about:` pages cannot be automated.

---

## Build & Verification

Build the XPI, single-file MCP zipapp (`android-browser-mcp.pyz`), and source archive locally:

```sh
python3 build.py
python3 -m unittest -v test_bridge.py test_navigation.py test_attach.py test_setup.py test_page_wait.py test_goal_step.py
node test_extension.js
node test_multiserver.js
node test_options.js
python3 smoke_mcp.py
python3 smoke_mcp.py --direct
python3 smoke_mcp.py --tls
# Isolated real desktop Firefox integration test (does not touch user profiles):
python3 test_firefox.py
```

See [VALIDATION.md](docs/VALIDATION.md) and [RELEASE_GATE.md](docs/RELEASE_GATE.md) for verified test matrices, benchmarks, and release gates.

* [v1.0.6 Release](https://github.com/tedin7/android-browser-bridge/releases/tag/v1.0.6) · [Download XPI](https://github.com/tedin7/android-browser-bridge/releases/download/v1.0.6/android-browser-bridge.xpi) · [Canvas & Game Input](docs/GAME_INPUT.md) · MIT License.
