## 1.0.6 — Show HN pre-launch hardening, smart dispatch, ref-keyed deltas, and AMO preparation

- **Unified release alignment (`1.0.6`):** Aligns the WebExtension manifest, Python MCP broker (`android-browser-mcp.pyz`), and release documentation on `1.0.6`, alongside the optional Android Companion `0.2.6-experimental`.
- **`browser_macro` & smart dispatch/recovery:** Adds high-level multi-step macro execution and resilient action dispatch with automatic `NOT_VISIBLE` navigation menu recovery, native ARIA `check` / `select` handling, and automatic `scrollIntoView` before interaction.
- **Ref-keyed `elementsDelta` & compact payloads:** Introduces ref-keyed incremental DOM diffs (`elementsDelta`) and tighter default payload shaping to cut token usage across multi-turn agent loops without losing element identity.
- **Xray React `_valueTracker` & closed Shadow DOM handling:** Improves form-filling compatibility on React-controlled inputs across Firefox Xray wrappers via `_valueTracker` synchronization and adds safer handling/reporting around closed Shadow DOM boundaries.
- **Faster page settle & startup:** Combines `webRequest` activity tracking with double-`requestAnimationFrame` (`rAF`) settle detection, skips redundant settle polls when `dom_changed` already confirms mutation, and uses lazy startup / fast-path dispatch to reduce round-trip latency.
- **UDS tunnel hardening & local secret isolation:** Hardens Unix Domain Socket (UDS) broker transport and preserves `secret_fill` local credential resolution so secrets stay out of model context.
- **WebMCP, MCP Tasks & MCP Apps:** Ships opt-in WebMCP page tool adapters, polling MCP Tasks (`browser_task`) with private result recovery, and bundled MCP Apps task status resources.
- **Mozilla AMO `web-ext lint` preparation:** Cleans manifest metadata, data-collection declarations, and packaging checks (`web-ext lint` clean) in preparation for Mozilla Add-ons signing and review.

## Attesa del caricamento, clic su voci nascoste, `browser_goal` (T-6510)

- `navigate`, `open` e `click` aspettano che il numero di elementi visibili sia stabile (2 letture a 0,4 s, massimo 6 s).
- Un clic su una voce di un menu chiuso (`NOT_VISIBLE`) segue l'`href` della voce oppure apre il menu principale e ripete il clic; il risultato riporta `autoRecovery`.
- Nuovo strumento `browser_goal`: Jev sceglie solo con probabilità almeno 0,7 e risponde all'«arrivato?» solo sopra 0,8 o sotto 0,2; il resto torna al modello. Senza chiave Jev restituisce la lista compatta.
- Solo lato server MCP: estensione e companion non cambiano. La versione del prodotto resta 1.0.5.

## 1.0.4 — Timed page input and canvas keyboard support

- press includes inferred/explicit physical code and location; page input mode avoids editing/focus defaults for canvas controls. Printable canvas input no longer attempts text insertion after keydown.
- press and drag accept bounded durationMs with event release on document interruption; drag moves are paced across the duration.
- SVG activation falls back to a coordinate-bearing click event while HTML elements retain native click defaults.
- no_visible_change reports missing DOM evidence rather than asserting that a canvas ignored input.
- New contracts, regression tests and real Firefox fixture checks; see docs/GAME_INPUT.md.

# 1.0 runtime candidate — not promoted

This checkout adds bounded active queues independent of retained history,
client-scoped credentials, durable action identities, compact result recovery,
separate MCP control workers and extension-enforced tab workflow leases.
`browser_step` combines fixed actions with explicit verification;
`browser_observe` returns bounded region snapshots/deltas; `browser_task`
persists cancellable workflows and private selected results.

A generated registry supplies input validation before browser dispatch and raw
Firefox output contracts. Observed references reject changed role/name/type;
optional document preconditions reject navigation changes before action.
DOM projection avoids unrequested descriptors and metadata-only enumeration.

Optional adapters include versioned MCP discovery, opt-in polling Tasks,
MCP Apps task status/cancel, JSON CLI with private artifact downloads,
disabled-by-default WebMCP, and local fixed CDP diagnostics. The separate Android
companion has a signed non-debuggable release candidate; native permissions and
one-use mutation approvals remain under local user control.

The release gate has concrete fixtures, independent state verification, actual
client usage parsers and bounded Codex/Claude launchers. No token-savings claim
or stable 1.0 promotion is made before the complete live benchmark and Android
candidate validation. Mozilla signing/marketplace, real MCP Apps host and native
physical-runtime validation remain separate gates. See docs/VALIDATION.md,
docs/RUNTIME_1_0_ROADMAP.md and companion/README.md.

The installer backs up the previous package and supports explicit package-only
rollback. Pairing is preserved. Existing running MCP processes load new tool
schemas only after their host reconnects/restarts them; replacing a package does
not restart another user's session.

# 0.3.1 development — lean MCP responses and fixed desktop layout audits

Compact browser_command responses are now the default: read starts at 2,000
text characters and 20 controls, locate at 20 controls, preserving refs, counts,
truncation, document/viewport evidence and safety metadata. Explicit limits win;
full restores the previous output and fields selects top-level properties.
Duplicate labels and long attributes/frame URLs are reduced with explicit flags.
Screenshot results in batches become MCP images rather than base64 inside JSON.

Updated agent guidance favors targeted DOM operations, confirmed devices and tab
IDs, batches and proportionate verification. Screenshots remain available when
visual evidence is required. Raw logs/HTML/tables should stay in evidence files.
Text response optimization also works with older installed Android extensions.

Extension 0.3.1 adds optional fixed inspect layout metadata and a desktop-only
viewport command. desktop_audit.py uses Firefox plus our MCP in a temporary
profile, without Playwright or arbitrary page JavaScript, and no screenshots
unless requested. Measured viewport matching and explicit limits prevent
claiming Android rendering or requested sizes that were not actually observed.

See docs/TOKEN_EFFICIENCY.md, docs/DESKTOP_AUDIT.md and docs/VALIDATION.md for
usage and measured verification. The XPI remains unsigned; no AMO approval.
