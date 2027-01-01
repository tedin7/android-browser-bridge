# Security Policy

## Reporting a Vulnerability

Please **do not** open public issues containing credentials, pairing tokens (`BB1.…`), private hostnames, or exploit payloads against real users.

To report a security issue privately:

1. Use GitHub's **Report a vulnerability** form on this repository (Security tab → Advisories) if enabled, or
2. Open a minimal public issue asking for a private contact channel without posting sensitive details or live URLs.

## Security Model & Boundaries

- **Explicit pairing consent:** No remote client can connect without a human pasting a single-use 5-minute `BB1.…` code into the extension UI and ticking the authorization checkbox.
- **No central relay:** Traffic moves directly between Firefox on Android and the Linux broker(s) you configure.
- **Fixed operations only:** Arbitrary remote JavaScript evaluation and shell execution are intentionally absent.
- **Shared browser profile caveat:** All paired brokers share the same Firefox profile, tabs, and authenticated cookies. Only pair brokers you trust.
- **Transport security:** Default bind is `127.0.0.1`. Use TLS (`--cert`/`--key` or a TLS reverse proxy) outside a trusted private LAN.
- **Prompt injection:** Web page content returned by `read`, `locate`, `inspect`, or `screenshot` is untrusted data.

## Supported Versions

| Component | Version | Security fixes |
| :--- | :--- | :--- |
| Linux MCP broker (`main`) | `v1.1.0` tag / `v1.0.6` release | Yes |
| Firefox WebExtension (`extension/`) | `1.0.6` | Yes |
