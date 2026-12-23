# ADR-0015: Reach the instance through Cloudflare Tunnel and Access, not Tailscale

Supersedes the access half of [ADR-0002](0002-oracle-always-free-over-owned-hardware.md); the hosting half stands.

Tailscale worked, but it puts a VPN client on every device that wants in. Several times, tracing an unrelated network problem on the phone or laptop ended in turning Tailscale off, which is a poor trade for an app opened every so often. Cloudflare Tunnel needs nothing on the phone, and on the Mac only a helper that runs while an `ssh` command does.

`cloudflared` on the instance dials out to Cloudflare, so the zero-public-inbound posture is unchanged and so is [ADR-0003](0003-close-ingress-not-the-public-ip.md): the public IP is still the outbound path. The accepted costs are a domain (about $11 a year), Cloudflare terminating TLS and so being able to read the traffic, and hostnames appearing in public Certificate Transparency logs.

Rejected:

- **Any other mesh VPN** (NetBird, ZeroTier, Headscale, plain WireGuard) — still a client on every device, which is the whole complaint.
- **Tailscale Funnel** — free and clientless, but it has no login in front.
- **A reverse proxy on an open port 443** — exposes the instance, and every app on it, directly.

## Consequences

- **Access is the only thing protecting Watch Next.** It has no login of its own, and it holds credentials that mark episodes watched. One wildcard application (`*.<domain>`) therefore gates every subdomain, rather than one application per hostname: a hostname added later and forgotten about is private, not public. A site meant to be public needs its own Bypass; the bare domain is outside the wildcard and unaffected.
- **Ports are published on `127.0.0.1` only.** The security list already blocks them from outside, but that would leave one firewall rule between the internet and an app with no login. Binding to loopback costs nothing, since `cloudflared` runs on the same host.
- **`/static` on the Watch Next hostname is a deliberate Bypass.** Browsers fetch the manifest without cookies, so behind Access it returns a login redirect and the Home Screen app loses its standalone display. `crossorigin="use-credentials"` would fix the manifest alone; the Home Screen icons and launch images are fetched by iOS, with no equivalent attribute to rely on. Everything under that path is already public in this repo. Never put anything private there.
- **`cloudflared` runs as a systemd service on the host, not in this Compose stack.** `deploy.sh` arrives over the tunnel, so a `docker compose up -d` that recreated the tunnel container would cut the connection performing it, possibly between stop and start.
- **The SSH route lives in `~/.ssh/config`, not in the scripts.** This is Cloudflare's documented client setup. The scripts say which host and the config says how to reach it, so `ssh`, `scp`, `deploy.sh` and `backup.sh` all take one route, and the domain stays out of this public repo. Putting the `ProxyCommand` in the scripts would copy it into both and leave plain `ssh` broken.
- **Tailscale is removed everywhere, the instance included.** If the tunnel fails, the way back in is the OCI console: re-add a port 22 ingress rule limited to your own IP, SSH to the public IP, then delete the rule. That needs nothing kept running or renewed, unlike an idle Tailscale node.
- **SSH can now pause for a browser login** when the Access session has expired. An unattended backup ([#1](https://github.com/seanhellman/yamtrack-selfhosted/issues/1)) would need an Access service token instead.
- **`URLS` lives in the instance's `.env`**, although it is neither secret nor variable between runs. This repo is public, and the domain is kept out of it. A missing value fails loudly, as a CSRF 403 at login.
