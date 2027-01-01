<p align="center">
  <a href="https://tedin7.github.io/android-browser-bridge/">
    <img src="site/headline.png" alt="Android Browser Bridge — Control real Firefox for Android over direct outbound HTTPS" width="800" />
  </a>
</p>

<p align="center">
  <strong>6.2ms tabs, -89% DOM, zero ADB required.</strong><br />
  Control real Firefox for Android from Linux MCP agents (Claude Code, Codex, OpenCode) over direct outbound HTTPS.
</p>

<p align="center">
  <a href="https://tedin7.github.io/android-browser-bridge/"><strong>Live Site</strong></a> ·
  <a href="README.it.md">Italiano</a> ·
  <a href="docs/QUICKSTART.en.md">Quickstart</a> ·
  <a href="#core-mcp-tools">12 MCP Tools</a> ·
  <a href="#measured-performance">Benchmarks</a> ·
  <a href="#limitations">Limitations</a> ·
  <a href="CONTRIBUTING.md">Contributing</a> ·
  <a href="SECURITY.md">Security</a>
</p>

<p align="center">
  <a href="https://github.com/tedin7/android-browser-bridge/actions/workflows/ci.yml"><img src="https://github.com/tedin7/android-browser-bridge/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="https://github.com/tedin7/android-browser-bridge/releases/tag/v1.0.6"><img src="https://img.shields.io/github/v/release/tedin7/android-browser-bridge" alt="Latest release" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-34d399.svg" alt="License: MIT" /></a>
  <a href="#quickstart"><img src="https://img.shields.io/badge/python-3.10%2B%20stdlib-22d3ee.svg" alt="Python 3.10+ stdlib" /></a>
  <a href="https://github.com/tedin7/android-browser-bridge/labels/good%20first%20issue"><img src="https://img.shields.io/github/issues/tedin7/android-browser-bridge/good%20first%20issue?label=good%20first%20issues" alt="Good First Issues" /></a>
</p>

<p align="center">
  <a href="https://tedin7.github.io/android-browser-bridge/"><picture><source srcset="site/demo.webp" type="image/webp"><img src="site/headline.png" width="800" alt="Android Browser Bridge protocol trace demo: BB1 pair, compact read, e1 click"></picture></a>
</p>

> [!WARNING]
> **Early-distribution caveats:** Python broker git tags on `main` reach **`v1.1.0`**, while the AMO-prepared WebExtension XPI (`extension/manifest.json`), `operations.json` (`productVersion`), and latest GitHub release are **`v1.0.6`**. Listed Mozilla Add-ons (AMO) review is pending (versions `v1.0.0`–`v1.0.3` are Mozilla-signed unlisted; standard stable Firefox for Android will not install unsigned `.xpi` files). All paired servers also share one Firefox profile and session cookies — do not pair untrusted servers.

Every user runs their own lightweight Python broker on their own Linux machine and pairs their own browser with an explicit single-use consent code (`BB1.…`). Traffic moves directly between Firefox on Android and your chosen Linux endpoint(s). Multiple independent servers (up to 16) can connect to the same Firefox simultaneously, each with its own pairing card, status indicator, per-server pause, and revoke control.

![Browser Bridge connection interface](docs/images/connections-desktop.png)

*Actual extension connection UI rendered with demo entries, not live user data. [Mobile preview](docs/images/connections-mobile.png) · [Interactive live site & protocol trace](https://tedin7.github.io/android-browser-bridge/).*

---

## Install & Mozilla AMO Status (`v1.0.6`)

* **Release & AMO status:** The `v1.0.6` extension XPI is linted (`web-ext lint` clean) and prepared for Mozilla Add-ons (AMO) signing and unlisted/listed review (see [AMO_SUBMISSION.md](docs/AMO_SUBMISSION.md)). Until the signed AMO artifact is published, standard stable Firefox for Android will not install an unsigned `.xpi`.
* **Immediate try-it paths today:**
  1. **Isolated desktop Firefox profile (fastest local test):** Run `python3 test_firefox.py` or load the built XPI into an isolated desktop Firefox profile to test the full MCP + WebExtension stack locally without touching your personal profile.
  2. **Firefox for Android Nightly / custom collection:** Install [Firefox Nightly for Android (IT)](docs/FIREFOX.md), enable developer mode in Settings → About Firefox (tap the logo 5 times), set `xpinstall.signatures.required` to `false` in `about:config`, and install `android-browser-bridge.xpi` from the [v1.0.6 release](https://github.com/tedin7/android-browser-bridge/releases/tag/v1.0.6).
  3. **Optional Android Companion (`0.2.6-experimental`):** For native Android UI interactions outside browser tabs (app launches, system dialogs, explicit URL/text/file sharing), see [companion/README.md](companion/README.md).

---

## Architecture

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="site/flow-dark.svg">
    <img src="site/flow-light.svg" width="800" alt="Three-step architecture: Linux MCP agents over stdio to zero-dependency Python broker to Firefox for Android WebExtension over outbound HTTPS">
  </picture>
</p>

```mermaid
flowchart LR
    MCP["MCP Clients (stdio)<br/>Claude Code · Codex · OpenCode"] <--> BRK["Linux Broker (bridge.py)<br/>Queue · Leases · Redaction"]
    BRK <-- "Outbound HTTPS (BB1 Pairing)" --> EXT["Firefox Android WebExtension<br/>DOM · Frames · WebMCP"]
    BRK <-. "Optional Outbound HTTPS" .-> CMP["Android Companion (Kotlin)<br/>AccessibilityService · Intents"]
```

* **Outbound-only from Android:** Firefox polls your broker over HTTPS (or HTTP on a trusted LAN). No inbound ports on Android, no USB cable, and no ADB daemon.
* **Multi-server capable:** One Firefox instance supports up to 16 independent servers simultaneously via separate `BB1.…` pairing codes. If one server goes offline, the others keep working ([MULTICLIENT.md (IT)](docs/MULTICLIENT.md)).
* **Zero third-party Python dependencies:** The Linux broker runs on Python 3.10+ standard library only and packages into a single `android-browser-mcp.pyz` zipapp.

---

## Measured Performance

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="site/bench-dark.svg">
    <img src="site/bench-light.svg" width="800" alt="Measured median latency from v0.1.2 to v0.2.2 and compact DOM UTF-8 byte reductions on OnePlus Pad 3">
  </picture>
</p>

Measured on an **OnePlus Pad 3**, **Firefox Android Nightly**, local fixture pages, and authenticated loopback HTTP (12 sequential samples; reproduced verbatim from [docs/VALIDATION.md](docs/VALIDATION.md)):

| Operation | Baseline median (`v0.1.2`) | Final median (`v0.2.2`) | Baseline p95 | Final p95 |
| :--- | ---: | ---: | ---: | ---: |
| `tabs` | 935.05 ms | **6.24 ms** | 1,241.22 ms | 7.63 ms |
| `read` | 935.07 ms | **12.32 ms** | 1,240.55 ms | 16.31 ms |
| `click` | 935.26 ms | **7.41 ms** | 1,255.16 ms | 10.12 ms |
| `fill` | 940.27 ms | **8.42 ms** | 1,243.44 ms | 15.41 ms |

Compact DOM default payload reductions (`v0.3.1`, Android extension `0.2.1`, local fixtures):

| Fixture / operation | Full UTF-8 bytes | Compact bytes | Reduction |
| :--- | ---: | ---: | ---: |
| Lab `read` | 7,700 B | 3,343 B | **-56.58%** |
| Lab `locate` | 3,287 B | 1,537 B | **-53.24%** |
| Large DOM `read` | 46,014 B | 4,886 B | **-89.38%** |
| Large DOM `locate` | 27,300 B | 2,176 B | **-92.03%** |

*Caveat: 12 samples on one tablet and loopback HTTP are not guarantees for every site, network, or device. Byte reductions are UTF-8 text sizes, not exact tokenizer counts. Pass `resultMode: "full"` for exact values.*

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

Add the agent skill directly:

```sh
npx skills add tedin7/android-browser-bridge
```

Or try it **without a phone in 30 seconds**:

```sh
python3 build.py
python3 smoke_mcp.py
python3 smoke_mcp.py --direct
python3 smoke_mcp.py --tls
# Full isolated desktop Firefox integration suite (never touches your profile):
python3 test_firefox.py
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

Guides: [Claude Code (IT)](docs/CLAUDE_CODE.md) · [Codex CLI (IT)](docs/CODEX.md) · [Install with LLM prompt (IT)](docs/INSTALL_WITH_LLM.md) · [Networking & TLS (IT)](docs/NETWORKING.md) · [Always-on & systemd](docs/ALWAYS_ON.md).

### 2. Pair Firefox

1. Ask your MCP assistant to run `browser_pair` (for example `{"device": "phone"}`). It generates a single-use `BB1.…` code valid for 5 minutes.
2. In Firefox, open **Extensions → Browser Bridge → Add a connection**.
3. Paste the `BB1.…` code, give the server a label, check **I authorize this connection**, and tap **Connect this browser**.
4. Wait for **Connected**, then ask your assistant to list tabs, read a page, or run a workflow.

### 3. Token-Efficient Operations & Protocol Adapters

* **Compact DOM & deltas (`read`, `locate`, `browser_observe`):** Responses default to bounded text (2,000 chars) and top 20 actionable controls with short `ref` handles (`e1`, `e2`, …) and ref-keyed `elementsDelta` diffs ([TOKEN_EFFICIENCY.md (IT)](docs/TOKEN_EFFICIENCY.md)).
* **Multi-step workflows (`browser_macro`, `browser_step`, `batch`):** Execute up to 25 ordered steps with smart dispatch/auto-recovery, `webRequest` + double-rAF page settle detection, and built-in assertions in a single MCP round trip.
* **WebMCP, MCP Tasks & MCP Apps:** Supports opt-in WebMCP page tool discovery/invocation, durable polling MCP Tasks (`browser_task`) with private artifact recovery, and bundled MCP Apps task status views ([CLI_JSON.md](docs/CLI_JSON.md), [RUNTIME_1_0_ROADMAP.md](docs/RUNTIME_1_0_ROADMAP.md)).
* **Desktop responsive & layout audits:** Audit desktop and responsive layouts in an isolated Firefox profile without Playwright ([DESKTOP_AUDIT.md (IT)](docs/DESKTOP_AUDIT.md)).

---

## Core MCP Tools

All 12 tools registered by `mcp_server.py` (covering 35 fixed browser operations):

| Tool | Purpose |
| :--- | :--- |
| `browser_pair` | Generate a single-use `BB1.…` pairing code (5-minute TTL) for a device name |
| `browser_devices` | List paired browsers, capabilities, and recent heartbeat status |
| `browser_command` | Run single fixed operations (`tabs`, `open`, `navigate`, `read`, `locate`, `inspect`, `click`, `fill`, `select`, `check`, `press`, `drag`, `scroll`, `frames`, `screenshot`, `batch`, `foreground`, `webmcp_*`, …) |
| `browser_contract` | Discover the precise input schema, side effects, and platform limits of one fixed operation |
| `browser_macro` | Run 1-turn compound workflows (`open_and_read`, `navigate_and_read`, `click_and_confirm_modal`, `click_and_wait`, `choose_option`, `fill_form`, `act_and_observe`, `read_tabs`) |
| `browser_step` | Execute a bounded fixed workflow on one tab under an extension-owned lease with explicit verification |
| `browser_goal` | Autonomous 1-call navigation, form-fill (`fields` + `submit`), blocker dismissal & extraction via fast Decision APIs + local ActionCache |
| `browser_observe` | Capture bounded region snapshots and ref-keyed `elementsDelta` diffs since `snapshotId` |
| `browser_task` | Submit, poll, or cooperatively cancel durable background workflows |
| `browser_status` | Inspect a `commandId` after a timeout before repeating any mutating action |
| `browser_metrics` | Aggregate command latency and queue time metrics (no page contents or tokens) |
| `browser_revoke` | Immediately invalidate a device credential and cancel queued commands |

---

## Security & Network Boundaries

* **Explicit pairing consent:** No remote client can connect without a human pasting a 5-minute single-use `BB1.…` token into the extension UI and ticking the authorization checkbox.
* **Per-server pause & global kill switch:** Pause any individual server connection from its card in the extension UI, tap **Pause all** to freeze all automation instantly, or call `browser_revoke` from Linux to invalidate tokens server-side.
* **Local credential isolation (`secret_fill`):** Sensitive secrets can be resolved locally on the Linux broker from restricted files/env vars (`0600`) and injected into form fields without exposing raw secret values in model prompts or logs.
* **No arbitrary remote JS or shell execution:** Only fixed, schema-validated browser operations execute in Firefox. The broker never logs page contents or tokens, and stores credentials with private permissions under `$XDG_STATE_HOME/android-browser-bridge`.
* **TLS & LAN bind precautions:** Default bind is `127.0.0.1` (loopback). Plain HTTP should only be used on a trusted private LAN; over the public Internet, terminate TLS directly via `--cert` / `--key` or behind a TLS reverse proxy ([NETWORKING.md (IT)](docs/NETWORKING.md)).
* **Honest caveats:**
  * **Not a per-server browser sandbox:** All paired servers share the same Firefox profile, tabs, and authenticated cookies. Do not pair untrusted servers to a browser holding sensitive sessions.
  * **Untrusted web content & prompt injection:** Web pages read by the agent are untrusted input and may contain prompt-injection payloads. Screenshots and `read` outputs can also expose sensitive on-screen data to the connected LLM.
  * **Android OS lifecycle:** Android may suspend Firefox when backgrounded or screen-locked; 24/7 unattended uptime is not guaranteed. Closed shadow roots and privileged `about:` pages cannot be automated.

---

## Limitations

What Android Browser Bridge does **not** do today, and when to use an established alternative instead:

- **Not a general desktop or headless test runner:** If you need CI browser automation, cross-engine Chromium/WebKit testing, or arbitrary JS evaluation, use **[Playwright](https://playwright.dev/)** (or Playwright MCP).
- **Not a full Android OS automation tool:** The WebExtension only operates web tabs inside Firefox (not `about:` pages, closed shadow roots, or native Android apps). If you need system-wide Android UI control or screen scraping, use **ADB / UIAutomator / [Appium](https://appium.io/)**. The optional Kotlin companion (`0.2.6-experimental`) covers narrow owner-approved native interactions only.
- **No listed AMO release yet:** Standard stable Firefox for Android blocks unsigned `.xpi` files. Until listed AMO signing finishes, use Firefox Nightly (`xpinstall.signatures.required = false`) or an isolated desktop Firefox profile.
- **Shared browser profile:** All paired servers (up to 16) share the same Firefox profile, tabs, and authenticated cookies — it is not a per-server sandbox.
- **No 24/7 uptime guarantee:** Android may suspend backgrounded or screen-locked Firefox, and switching networks can interrupt polls.
- **Byte reductions are not exact token counts:** Compact DOM numbers in `docs/VALIDATION.md` measure UTF-8 text bytes on local fixtures across 12 samples on one tablet, not guaranteed tokenizer savings across all sites.

---

## Help Build It

No Android phone, Mozilla credentials, or paid API keys are needed for most contributions — just Python 3.10+ and Node.js 20+. Paste this into your coding agent:

> Clone `https://github.com/tedin7/android-browser-bridge`, read `CONTRIBUTING.md` and `AGENTS.md`, run `python3 generate_operations.py --check` and `python3 -m unittest -q test_public_hygiene.py`, then pick an open `good first issue` and propose a minimal PR.

See [CONTRIBUTING.md](CONTRIBUTING.md), [JOIN.md](JOIN.md), [docs/ROADMAP.md](docs/ROADMAP.md), and the [good first issues](https://github.com/tedin7/android-browser-bridge/labels/good%20first%20issue) list.

---

## Build & Verification

```sh
python3 generate_operations.py --check
python3 -m unittest -q test_public_hygiene.py
python3 build.py
python3 -m unittest -v test_bridge.py test_navigation.py test_attach.py test_setup.py test_page_wait.py test_goal_step.py
node test_extension.js && node test_multiserver.js && node test_options.js
python3 smoke_mcp.py && python3 smoke_mcp.py --direct && python3 smoke_mcp.py --tls
# Isolated real desktop Firefox integration test (does not touch user profiles):
python3 test_firefox.py
```

Release pipeline: `generate_operations.py --check` → `build.py` → `web-ext lint` → `smoke_mcp.py` → `test_firefox.py` → tag & GitHub Release (`android-browser-bridge.xpi` + `android-browser-mcp.pyz` + `android-browser-bridge-bundle.zip`) → optional AMO `web-ext sign --channel unlisted`.

See [VALIDATION.md](docs/VALIDATION.md) and [RELEASE_GATE.md](docs/RELEASE_GATE.md) for verified test matrices, benchmarks, and release gates.

* [v1.0.6 Release](https://github.com/tedin7/android-browser-bridge/releases/tag/v1.0.6) · [Download XPI](https://github.com/tedin7/android-browser-bridge/releases/download/v1.0.6/android-browser-bridge.xpi) · [Canvas & Game Input](docs/GAME_INPUT.md) · MIT License.
