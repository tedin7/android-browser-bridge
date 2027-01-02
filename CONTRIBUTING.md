# Contributing to Android Browser Bridge

Thanks for considering a contribution! **Android Browser Bridge** runs on **Python 3.10+ standard library only** and **vanilla JavaScript** — no `pip install`, no `npm install`, and no physical Android device are required for most contributions.

## Quick Setup

```sh
git clone https://github.com/<your-username>/android-browser-bridge.git
cd android-browser-bridge

# Enable the public-hygiene pre-commit hook (blocks accidental IPs, emails, tokens)
git config core.hooksPath .githooks
```

Requirements:
- **Python 3.10+** (standard library only)
- **Node.js 20+** (for the WebExtension, options UI, contracts, and CDP JS test suites)
- **Optional:** Firefox desktop + `web-ext` (only for `test_firefox.py`, `test_multiserver_firefox.py`, and AMO linting)
- **Optional:** JDK 21, Gradle 8.9, Android SDK 35 (only for `companion/`)

## Project Layout

| Path | What lives here |
| :--- | :--- |
| `bridge.py`, `mcp_server.py`, `mcp_macros.py`, `goal_step.py`, `decision_engine.py` | Zero-dep Linux broker & MCP server (`android-browser-mcp.pyz`) |
| `operations.json`, `operation_registry.py`, `operation_validator.js` | Single source of truth for fixed browser operations & schemas |
| `generate_operations.py` | Generates `extension/operations.generated.js` and `docs/OPERATIONS.md` |
| `extension/` | Firefox WebExtension (plain JS/HTML/CSS, Manifest V2 for Firefox Android) |
| `companion/` | Optional experimental Kotlin Android companion (AccessibilityService + Intents) |
| `scripts/` | Termux / systemd tunnel & supervisor templates |
| `docs/` | Setup, networking, security, and protocol documentation |
| `test_*.py`, `test_*.js`, `test_*.mjs` | Unit and contract test suites |

## Running Tests Locally

Run `python3 run_tests.py` for the offline checks below. Use `--contracts`
(includes public hygiene), `--python` or `--node` to select individual groups.
Flags combine. Use `--smoke` to build the zipapp, run the launcher, attach and
setup tests that need it, then run all three smoke modes. Use `--firefox` for
the desktop browser suites. `--all` includes both optional groups. The final
table lists each result and the runner exits nonzero if any check fails.

### 1. Contract drift & public hygiene (fast, <1 s)

```sh
python3 generate_operations.py --check
python3 -m unittest -q test_public_hygiene.py
```

### 2. All Python unit tests (no Firefox or build required)

```sh
python3 -c "
import glob, subprocess, sys
skip = {'test_firefox.py', 'test_multiserver_firefox.py', 'test_pyz_main.py'}
tests = sorted(f for f in glob.glob('test_*.py') if f not in skip)
raise SystemExit(subprocess.call([sys.executable, '-m', 'unittest', '-q'] + tests))
"
```

*(Note: `test_pyz_main.py` tests the built `android-browser-mcp.pyz` zipapp and its bytecode cache — run it after `python3 build.py`, without `-B` / `PYTHONDONTWRITEBYTECODE=1`.)*

### 3. All Node/JS test suites (no npm install required)

```sh
for f in test_*.js test_*.mjs; do
  echo "=== $f ==="
  node "$f" || exit 1
done
```

### 4. Build & packaged MCP smoke tests

```sh
python3 build.py
python3 -m unittest -q test_pyz_main.py
python3 smoke_mcp.py
python3 smoke_mcp.py --direct
python3 smoke_mcp.py --tls
```

### 5. Optional: real desktop Firefox & WebExtension lint

```sh
python3 test_firefox.py
python3 test_multiserver_firefox.py
npm exec --yes --package web-ext@10 -- web-ext lint --source-dir extension
```

### 6. Optional: Android Companion (`companion/`)

```sh
cd companion
gradle :app:testDebugUnitTest :app:lintDebug :app:assembleDebug
```

## Making Changes

1. **Keep zero runtime dependencies.** The broker and MCP server must stay Python 3.10+ stdlib only; `extension/` must stay plain unminified JS with no bundler or remote code (Mozilla AMO requirement).
2. **Changing an operation schema?** Edit `operations.json` (and `operation_validator.js` if validation logic changes), then regenerate:
   ```sh
   python3 generate_operations.py
   python3 generate_operations.py --check
   node test_generated_contracts.js
   ```
   Never hand-edit `extension/operations.generated.js` or `docs/OPERATIONS.md`.
3. **Changing extension UI or docs?**
   - Respect privacy and security boundaries: no credentials, personal emails, public IPs, or hostnames in tracked files (`test_public_hygiene.py` enforces this).
   - Keep English and Italian strings in sync where applicable (`extension/options.js`, `README.md` / `README.it.md`).
4. **Honest verification claims:** In your PR description, list the exact commands you ran and state clearly whether a change was verified with unit tests only, isolated desktop Firefox, or physical Android. Do not claim Android or AMO verification you did not run.

## Pull Request Checklist

- [ ] Focused, minimal diff addressing one issue
- [ ] `python3 generate_operations.py --check` passes
- [ ] `python3 -m unittest -q test_public_hygiene.py` passes
- [ ] Relevant `test_*.py` and/or `node test_*.js` suites pass (new test added for behavior changes)
- [ ] `python3 build.py` + `smoke_mcp.py` pass if broker/packaging files changed
- [ ] No new third-party runtime dependencies, secrets, public IPs, or personal emails
- [ ] Honest test notes (unit / desktop Firefox / Android)

## Good First Issues & Community

- Start with issues labeled [`good first issue`](https://github.com/tedin7/android-browser-bridge/labels/good%20first%20issue) — most need only Python 3.10+ and Node.js.
- Security bugs: please do not post credentials, tokens, or exploit payloads against real users in public issues; describe reproduction steps on a local fixture.
- License: MIT (see [LICENSE](LICENSE)). By submitting a pull request, you agree your contribution is licensed under the MIT License.
