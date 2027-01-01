# Agent Instructions — Android Browser Bridge

This project controls a user-authorized Firefox browser through an opt-in WebExtension over direct outbound HTTPS.

## Non-Negotiable Safety Rules

- Preserve loopback defaults (`127.0.0.1`), explicit `BB1` pairing consent, explicit device selection, and fixed schema-validated commands.
- **Never** add arbitrary remote JavaScript execution or shell execution.
- **Never** log credentials, pairing codes, tokens, or page contents.
- Keep **zero third-party runtime dependencies** (Python 3.10+ stdlib only; plain unminified JS in `extension/`).
- Never commit public IPv4 addresses, personal emails, private keys, or credentials (`test_public_hygiene.py` enforces this).

## Working in This Repository

1. Build the single-file zipapp before running post-build tests:
   ```sh
   python3 build.py
   ```
   (The installation tests detect the bridge from its manifest, not the folder name, so any worktree name works.)
2. Check contract drift and hygiene after edits:
   ```sh
   python3 generate_operations.py --check
   python3 -m unittest -q test_public_hygiene.py
   ```
3. Run unit tests matching the files you touched:
   - Python: `python3 -m unittest -v test_bridge.py test_navigation.py test_tool_schema_policy.py`
   - Node/JS: `node test_extension.js && node test_multiserver.js && node test_options.js`
   - Smoke: `python3 smoke_mcp.py && python3 smoke_mcp.py --direct && python3 smoke_mcp.py --tls`
4. Never hand-edit `extension/operations.generated.js` or `docs/OPERATIONS.md`; edit `operations.json` and run `python3 generate_operations.py`.
5. State honestly in PRs whether you ran unit tests only, isolated desktop Firefox (`test_firefox.py`), or physical Android.

## Software Craft

Software is art. There is beauty and elegance in code.
