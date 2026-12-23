# ADR-0015: Reach the instance through Cloudflare Tunnel and Access, not Tailscale

Supersedes the access half of [ADR-0002](0002-oracle-always-free-over-owned-hardware.md); the hosting half stands.

Tailscale worked, but it puts a VPN client on every device that wants in. Several times, tracing an unrelated network problem on the phone or laptop ended in turning Tailscale off, which is a poor trade for an app opened every so often. Cloudflare Tunnel needs nothing on the phone, and on the Mac only a helper that runs while an `ssh` command does.

`cloudflared` on the instance dials out to Cloudflare, so the zero-public-inbound posture is unchanged and so is [ADR-0003](0003-close-ingress-not-the-public-ip.md): the public IP is still the outbound path. The accepted costs are a domain (about $11 a year), Cloudflare terminating TLS and so being able to read the traffic, and hostnames appearing in public Certificate Transparency logs.

Rejected:

- **Any other mesh VPN** (NetBird, ZeroTier, Headscale, plain WireGuard) — still a client on every device, which is the whole complaint.
- **Tailscale Funnel** — free and clientless, but it has no login in front.
- **A reverse proxy on an open port 443** — exposes the instance, and every app on it, directly.

## Consequences

- **Access is the only thing protecting Watch Next.** It has no login of its own, and it holds credentials that mark episodes watched. Every hostname gets its Access application *before* its tunnel route exists; a route without one is public the moment it is saved.
- **`/static` on the Watch Next hostname is a deliberate Bypass.** Browsers fetch the manifest without cookies, so behind Access it returns a login redirect and the Home Screen app loses its standalone display. Everything under that path is already public in this repo. Never put anything private there.
- **`cloudflared` runs as a systemd service on the host, not in this Compose stack.** `deploy.sh` arrives over the tunnel, so a `docker compose up -d` that recreated the tunnel container would cut the connection performing it, possibly between stop and start. The host also serves apps that are not part of this stack.
- **The scripts need no change.** `~/.ssh/config` on the Mac gives `martlab` a `ProxyCommand`, so `ubuntu@martlab` means the same thing by a different route, and its known host key still matches.
- **SSH can now pause for a browser login** when the Access session has expired. An unattended backup ([#1](https://github.com/seanhellman/yamtrack-selfhosted/issues/1)) would need an Access service token instead.
- **`URLS` lives in the instance's `.env`**, although it is neither secret nor variable between runs. This repo is public, and the domain is kept out of it. A missing value fails loudly, as a CSRF 403 at login.
