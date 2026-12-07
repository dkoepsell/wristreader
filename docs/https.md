# Giving the server an HTTPS address

The watch has no internet connection of its own: Garmin Connect on your phone fetches each
request for it, and it will only fetch from `https://` addresses whose certificate is valid.
A plain `http://` address or a self-signed certificate will fail on the watch (usually
with error -400 or -1001), even when it works in a browser.

Keep the server itself on `127.0.0.1` (the default) and put one of these in front of it.

## Tailscale Funnel (free, simplest)

1. Install [Tailscale](https://tailscale.com) on the server machine and sign in.
2. Enable HTTPS certificates and Funnel for your tailnet (the admin console asks the first time).
3. `tailscale funnel --bg 8788`

Your address is `https://<machine-name>.<tailnet-name>.ts.net`. Funnel makes it reachable
from the internet, which the phone needs; the token keeps everyone else out.

## Cloudflare Tunnel

With a domain on Cloudflare, a named tunnel gives a stable address:

```sh
cloudflared tunnel login
cloudflared tunnel create wristreader
cloudflared tunnel route dns wristreader books.example.com
cloudflared tunnel run --url http://localhost:8788 wristreader
```

(`cloudflared tunnel --url http://localhost:8788` also works without a domain, but gives a
new random address each time, which you would have to re-enter on the watch.)

## Your own reverse proxy

On a server with a public address and a domain name, [Caddy](https://caddyserver.com) gets
a certificate by itself:

```
books.example.com {
    reverse_proxy 127.0.0.1:8788
}
```

## Checking

Open `https://<your address>/health` in your phone's browser: it should show `{"ok": true}`.
Then `curl -H "Authorization: Bearer <token>" https://<your address>/books` from anywhere
should list your books.
