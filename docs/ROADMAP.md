# Roadmap — Android Browser Bridge

## Completed

- **v0.2.x:** Sub-15 ms median local latency (removed 1 s extension polling delay), resident page engine, concurrent cross-page scheduling.
- **v0.3.0:** Multi-server architecture (up to 16 independent brokers per Firefox instance), per-server pause/revoke, global kill switch.
- **v0.3.1:** Compact default DOM responses (-89.4% read bytes, -92.0% locate bytes on large fixtures) and isolated desktop layout audits.
- **v1.0.x:** Durable MCP Tasks (`browser_task`), region snapshots with ref-keyed deltas (`browser_observe`), bounded leased workflows (`browser_step`), compound macros (`browser_macro`), operation contract discovery (`browser_contract`), opt-in WebMCP adapters, and `browser_goal`.

## Near Term

- Publish Mozilla AMO-signed XPI so standard stable Firefox for Android installs without `about:config` flags.
- Align version metadata and release automation across `operations.json`, `extension/manifest.json`, `README.md`, and GitHub Releases.
- Complete English translations for the remaining Italian-only guides in `docs/` (keeping `.it.md` counterparts).
- Add `prefers-color-scheme: dark` and EN/IT WebMCP + privacy localization to `extension/`.
- Ship `run_tests.py` unified zero-dep test runner and `--print-config {generic,opencode,cursor}` in `install.py`.

## Longer Term

- Community device compatibility matrix across Firefox Android forks (Nightly, Mull, Fennec, IronFox, IceRaven).
- Hardened TLS onboarding helpers and automated multi-network recovery benchmarks.
- Expanded MCP Apps task status views and Android Companion intent coverage.
