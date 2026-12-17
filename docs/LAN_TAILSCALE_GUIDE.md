# LAN & Tailscale Access Guide

AnisGuard binds exclusively to loopback (`127.0.0.1`) by default so no local memory, repository index, or control surface is exposed on your network without explicit opt-in.

## Recommended Option: Tailscale (Encrypted Overlay)

Using Tailscale avoids opening firewall ports to your local Wi-Fi subnet while keeping traffic end-to-end encrypted via WireGuard:

1. Install and sign in to Tailscale on both your workstation and peer device.
2. Keep AnisGuard's local dashboard on `127.0.0.1:<port>` (do not bind `0.0.0.0`).
3. Expose the loopback port strictly inside your tailnet via `tailscale serve`:
   ```bash
   tailscale serve --https=443 http://127.0.0.1:8765
   ```
4. Verify only your tailnet devices can reach the URL, and stop serving when finished:
   ```bash
   tailscale serve reset
   ```

## Alternative: Scoped Local LAN with UFW Firewall

If you run a loopback-adjacent companion bridge on a trusted home LAN:

1. Restrict firewall ingress strictly to your private RFC1918 subnet rather than opening a port globally:
   ```bash
   sudo ufw allow from 192.168.1.0/24 to any port 45880 proto tcp
   ```
2. Pair clients using short-lived session tokens and keep sensitive scopes (thread switching, remote controls, read-only code diffs) default-OFF until explicitly opted in.
3. For outbound quick tunnels behind strict UDP firewalls, prefer HTTP/2 transport (`cloudflared tunnel --protocol http2`) so QUIC/UDP blocks do not stall tunnel startup.

## Security Checklist

- Never expose unauthenticated AnisGuard write endpoints to `0.0.0.0` or the public internet.
- For cross-repository read-only inspection from an outside bench, launch `gem-core` with `ANISGUARD_OBSERVER_MODE=1` and `ANISGUARD_OBSERVER_PEERS=/path/a:/path/b` so zero repository or learning mutations can occur.
