# Join — Android Browser Bridge

Android Browser Bridge is designed so both human contributors and AI coding agents can ship meaningful improvements without a physical Android phone, Mozilla credentials, or paid API keys.

## Good First Tracks

| Track | Requirements | Examples |
| :--- | :--- | :--- |
| **Docs & i18n** | Markdown editor | Translate Italian guides in `docs/` to English while keeping `.it.md` originals |
| **WebExtension UI** | Node.js 20+ | Dark theme (`prefers-color-scheme`), EN/IT localization, accessibility |
| **Python Broker & CLI** | Python 3.10+ stdlib | Client config snippet printers, `--pretty` / `--version` CLI flags, unified test runner |
| **Device Reports** | Firefox Android variant | Compatibility notes for Nightly, Mull, Fennec, IronFox, or IceRaven in GitHub Discussions |

## 3-Minute Setup

```sh
git clone https://github.com/tedin7/android-browser-bridge.git
cd android-browser-bridge
git config core.hooksPath .githooks
python3 generate_operations.py --check
python3 -m unittest -q test_public_hygiene.py
```

## Pick an Open Issue

Browse [`good first issue`](https://github.com/tedin7/android-browser-bridge/labels/good%20first%20issue) or paste the prompt from our [live site](https://tedin7.github.io/android-browser-bridge/#send-agent) into your coding agent.

See [CONTRIBUTING.md](CONTRIBUTING.md) for the full test matrix and PR checklist.
