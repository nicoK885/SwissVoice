# Secure iPhone access

> **Status: not yet performed.** Nothing in this guide has been tested with a physical
> iPhone or a live `tailscale serve` setup. Treat every step as pending until someone
> has done it and filled in [IPHONE_CHECKLIST.md](IPHONE_CHECKLIST.md).

SwissVoice runs on your Windows PC. To use it from an iPhone you need three separate
things. Do not assume one implies another:

| Requirement | Why | Provided by |
|---|---|---|
| **Private network access** | The phone must reach the PC without exposing it to the internet | Tailscale tailnet |
| **HTTPS with a trusted certificate** | Safari only allows microphone access (`getUserMedia`) in a secure context | `tailscale serve` with tailnet HTTPS certificates (`*.ts.net`) |
| **Authorisation** | Only you may use the transcription endpoint | The tailnet **access-control policy** (optionally plus `SWISSVOICE_ACCESS_TOKEN`) |

Plain `http://192.168.x.x:8000` on your Wi-Fi **does not work** for recording on iPhone
(no secure context) and must not be used.

## Who can reach a Served service

Owning a device is not what grants access. According to Tailscale's documentation,
access-control rules apply to Serve like to any other service, and the **default
policy of a new tailnet allows every device in the tailnet to reach every other
device**. In practice:

- If you are the only user of your tailnet and have not shared this PC, only your
  own devices can reach SwissVoice.
- If other people are members of your tailnet, they can reach it too unless your
  policy (ACLs or grants, admin console → **Access controls**) restricts access to
  this PC.
- If you have **shared** this PC with other tailnets, those users may be able to reach
  it as well. Check the machine's sharing settings before enabling Serve.

Sources: <https://tailscale.com/kb/1312/serve>, <https://tailscale.com/kb/1018/acls>.
Setting `SWISSVOICE_ACCESS_TOKEN` adds a second, independent check.

## Recommended setup: Tailscale Serve

Tailscale Serve terminates HTTPS on the PC and forwards to SwissVoice on `127.0.0.1`.
SwissVoice keeps listening on localhost, so nothing on your LAN or the internet can
reach it directly; only devices that the tailnet policy allows can reach the Serve URL.

### 1. One-time tailnet setup

1. Install Tailscale on the PC (already installed on the development PC) and on the
   iPhone (App Store), and log in to the **same** tailnet on both.
2. Admin console → **DNS**: enable **MagicDNS** (prerequisite), then **HTTPS
   Certificates**.
   - Certificates are recorded in public Certificate Transparency logs, which
     publishes the machine's full name (`<pc-name>.<tailnet>.ts.net`). Rename the PC
     in Tailscale first if its name reveals anything sensitive
     (<https://tailscale.com/kb/1153/enabling-https>).
3. Review **Access controls** and the PC's sharing settings as described above.

### 2. Start SwissVoice (localhost only)

```powershell
cd backend
uv run swissvoice serve           # listens on http://127.0.0.1:8000
```

Keep `SWISSVOICE_HOST=127.0.0.1` (the default). Optionally set `SWISSVOICE_ACCESS_TOKEN`
in `.env`; the app then asks for the token once and stores it on the device.

### 3. Publish to the tailnet with HTTPS

Commands as listed by `tailscale serve --help` of the installed CLI (v1.102.4). The
official Serve page documents the foreground form `tailscale serve <port>`.

```powershell
tailscale serve --bg 8000         # background; or "tailscale serve 8000" until Ctrl+C
tailscale serve status            # shows https://<pc-name>.<tailnet>.ts.net
```

Open the shown `https://<pc-name>.<tailnet>.ts.net` URL in Safari on the iPhone.

To stop publishing: `tailscale serve reset`.

> **Never** use `tailscale funnel`: Funnel makes the service available to the **public
> internet**. Likewise, do not forward router ports or open firewall ports for SwissVoice.

Serve adds `Tailscale-User-Login`/`-Name` headers to proxied requests; SwissVoice does
not use them in V0.1.

### 4. Verify each requirement separately

| Check | How | Expected |
|---|---|---|
| Private | On a device **outside** the tailnet (e.g. phone on mobile data with Tailscale off) open the URL | Does not load |
| Private | `curl http://<PC LAN IP>:8000/api/health` from another LAN device | Connection refused (SwissVoice listens on 127.0.0.1) |
| Policy | If others are in your tailnet: try the URL from one of their devices | Does not load if your policy restricts it |
| HTTPS | Safari address bar on the iPhone | Lock icon, no certificate warning |
| Secure context | Safari → tap the mic button | iOS asks for microphone permission (not the "requires HTTPS" message) |
| Auth (optional token) | Open the URL in a private tab | App asks for the access token; `/api/providers` returns 401 without it |
| Microphone | Record 5 s, play back | Your voice is audible in the preview |

Then work through [IPHONE_CHECKLIST.md](IPHONE_CHECKLIST.md).

## Install on the Home Screen

Safari → Share → **Add to Home Screen**. The app opens full screen with the SwissVoice
icon. The service worker caches only the app shell; recordings, transcripts and
history always come from the server. iOS may ask for microphone permission again
for the Home Screen app.

Use the production build served by FastAPI (`scripts/start.ps1`) from the iPhone. The
Vite development server is for desktop development only.

## Alternatives

- **Cloudflare Tunnel + Cloudflare Access**: works, but routes traffic through
  Cloudflare and requires an Access policy; without Access the app would be public.
- **Self-signed certificate on the LAN**: requires installing and fully trusting a
  custom root CA on the iPhone, and still needs `SWISSVOICE_HOST=0.0.0.0` plus an
  access token. More fragile; not recommended.
- **Cloud deployment**: the backend is configured by environment variables and can run
  behind any HTTPS reverse proxy with authentication. Not part of V0.1.

## What was verified (and what was not)

Verified:
- The backend binds to `127.0.0.1` by default and refuses non-loopback binding without
  a token (automated test).
- The installed Tailscale CLI (v1.102.4) lists `tailscale serve --bg`, `status` and `reset`.
- Access rules, the default allow-all policy, the MagicDNS prerequisite and the
  Certificate Transparency note were checked against Tailscale's documentation on 2026-10-28.

Not verified (pending):
- `tailscale serve` was **not** executed; no Serve, Funnel, sharing or firewall change was made.
- HTTPS reachability, tailnet policy behaviour and every step on a physical iPhone.
- Automated tests used Chrome with an emulated phone viewport and MP4 test audio. That is
  **not** a Safari test and does not replace the checklist.
