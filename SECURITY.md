# Security Policy

## Reporting a vulnerability

Do **not** open a public issue containing secrets, tokens, private hostnames,
or exploitable details.

Use GitHub's private security advisory feature for this repository:

1. Open the **Security** tab.
2. Choose **Report a vulnerability**.
3. Include the affected component, reproduction steps, and impact.

If private advisories are unavailable, contact the repository owner through
the contact method listed on their GitHub profile.

## Scope

This is a single-node personal homelab. The most valuable assets are:

- personal files, photos, notes, and books
- Telegram bot tokens and Watson API tokens
- application database passwords
- the restic backup password
- the private knowledge base

## Operational security rules

- Never commit `.env`, tokens, private keys, or real internal hostnames.
- `watsond` must stay bound to `127.0.0.1` and be reached remotely only through
  Tailscale Serve.
- Tailscale Funnel must not be used for Watson.
- Telegram bots must enforce a user-ID allowlist.
- Applications must not receive the Docker socket or privileged mode.
- The AI assistant must not have Docker, systemd, or shell access.
- Public access is limited to selected apps behind Cloudflare Tunnel and Caddy.
- Public access is not enabled until a backup restore drill has succeeded.

## Secret rotation

If a secret is exposed:

1. Revoke it at the source (BotFather, API provider, Tailscale, database).
2. Generate a replacement.
3. Update the relevant environment file.
4. Restart only the affected service.
5. Verify the old credential no longer works.
6. Record the rotation without recording the value.

## Supported versions

Only the current `main` branch is supported.
