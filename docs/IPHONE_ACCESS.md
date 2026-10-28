# Secure iPhone access

SwissVoice runs on your Windows PC. To use it from an iPhone you need three separate
things. Do not assume one implies another:

| Requirement | Why | Provided by |
|---|---|---|
| **Private network access** | The phone must reach the PC without exposing it to the internet | Tailscale tailnet |
| **HTTPS with a trusted certificate** | Safari only allows microphone access (`getUserMedia`) in a secure context | `tailscale serve` (Let's Encrypt cert for `*.ts.net`) |
| **Authentication** | Only you may use the transcription endpoint | Tailnet membership + ACLs (optionally `SWISSVOICE_ACCESS_TOKEN`) |

Plain `http://192.168.x.x:8000` on your Wi-Fi **does not work** for recording on iPhone
(no secure context) and must not be used.

## Recommended setup: Tailscale Serve

Tailscale Serve terminates HTTPS on the PC and forwards to SwissVoice on `127.0.0.1`.
It is reachable only from devices logged into your tailnet. SwissVoice itself keeps
listening on localhost, so nothing on your LAN or the internet can reach it directly.

### 1. One-time tailnet setup

1. Install Tailscale on the PC (already installed on this machine) and on the iPhone
   (App Store), and log in to the **same** tailnet on both.
2. In the Tailscale admin console → **DNS**: enable **MagicDNS** and **HTTPS Certificates**.
3. Optional but recommended: in **Access controls**, restrict who may reach the PC
   (for a personal tailnet, the default "only my devices" policy is sufficient).

### 2. Start SwissVoice (localhost only)

```powershell
cd backend
uv run swissvoice serve           # listens on http://127.0.0.1:8000
```

Optionally set `SWISSVOICE_ACCESS_TOKEN` in `.env` for a second layer of protection;
the app will then ask for the token once and store it on the device.

### 3. Publish to the tailnet with HTTPS

In an elevated or normal PowerShell (Tailscale CLI 1.52+ syntax, checked with 1.102):

```powershell
tailscale serve --bg 8000
tailscale serve status            # shows https://<pc-name>.<tailnet>.ts.net
```

Open the shown `https://<pc-name>.<tailnet>.ts.net` URL in Safari on the iPhone.

To stop publishing: `tailscale serve reset`.

> **Never** use `tailscale funnel`: Funnel publishes the service to the **public
> internet**. Likewise, do not forward router ports to SwissVoice.

### 4. Verify each requirement separately

| Check | How | Expected |
|---|---|---|
| Private | On a device **outside** the tailnet (e.g. phone on mobile data with Tailscale off) open the URL | Does not load |
| Private | `curl http://<PC LAN IP>:8000/api/health` from another LAN device | Connection refused (SwissVoice listens on 127.0.0.1) |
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

## Development server from the iPhone

For UI development you can also expose the Vite dev server (`npm run dev`, port 5173)
with `tailscale serve --bg 5173`. Vite proxies `/api` to the backend. Prefer the
production build served by FastAPI for normal use.

## Alternatives

- **Cloudflare Tunnel + Cloudflare Access**: works, but routes traffic through
  Cloudflare and requires an Access policy; without Access the app would be public.
- **Self-signed certificate on the LAN**: requires installing and fully trusting a
  custom root CA on the iPhone, and still needs `SWISSVOICE_HOST=0.0.0.0` plus an
  access token. More fragile; not recommended.
- **Cloud deployment**: the backend is configured by environment variables and can run
  behind any HTTPS reverse proxy with authentication. Not part of V0.1.

## What was verified

- The backend refuses non-loopback binding without a token (automated test).
- The Tailscale CLI on the development PC supports `tailscale serve --bg <port>` (help output, v1.102.4).
- `tailscale serve` was **not** executed and no device was connected. HTTPS, tailnet
  reachability and Safari microphone access on a physical iPhone are **unverified**.
