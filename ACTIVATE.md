# ⚡ Activate Whitty Hybrid on your PC

**Live app:** https://whitty-hybrid.vercel.app
**Your bridge token:** `b6b8d9818bd3791d4903a7b9e3a723ec`
*(already stored on Vercel — you paste the same value into the daemon)*

> ⚠️ **Clone the right branch.** `git clone` alone gives you `main`, which is still the empty starter.
> Use `-b arena/918f92fd-whitty-hybrid`, or run `git checkout` on the existing clone (Step 0b).

---

## Step 0 — Get the code

**Fresh clone (correct way):**
```bash
git clone -b arena/918f92fd-whitty-hybrid https://github.com/kennedy-blip/whitty-hybrid.git
cd whitty-hybrid
```

**Already cloned and seeing `The argument 'scripts\activate.ps1' ... does not exist`?** You're on `main`. Fix it in place — no re-clone:
```powershell
git fetch origin arena/918f92fd-whitty-hybrid
git checkout arena/918f92fd-whitty-hybrid
```
Then continue with Step 1.

---

## Step 1 — One command

### Windows (PowerShell)
```powershell
$env:BRIDGE_TOKEN="b6b8d9818bd3791d4903a7b9e3a723ec"
powershell -ExecutionPolicy Bypass -File .\scripts\activate.ps1
```
or, shorter, from the repo root:
```powershell
.\whitty.ps1
```

### macOS / Linux
```bash
BRIDGE_TOKEN=b6b8d9818bd3791d4903a7b9e3a723ec bash whitty.sh
```

The script: finds Python (prefers 3.13/3.12 when available) → creates `.venv` (rebuilds it if a different Python made it) → installs `fastapi/uvicorn/psutil/websockets` → starts the daemon on `:8765` → verifies `/health` → opens a Cloudflare tunnel → **prints the URL to paste into the app**.

### Zero-prompt option
Put the token in `daemon/.env` (gitignored) instead of the environment:
```bash
cp daemon/.env.example daemon/.env     # then edit BRIDGE_TOKEN=...
```
The daemon loads that file automatically, so a plain `python daemon/main.py` is enough.

---

## Step 2 — Connect the web app
1. Open https://whitty-hybrid.vercel.app
2. Card **🔗 Connect my PC** → paste the `https://….trycloudflare.com` URL → **Save & Test**
3. Badge turns **● Daemon Online** ✅

No tunnel? Use `http://<your-PC-LAN-IP>:8765` — same Wi-Fi only.

---

## Step 3 — Use it
| Feature | What to click |
|---|---|
| DNS / SSL / CORS / API health | **Tools → Cloud Sentinel** (runs on Vercel) |
| Wi-Fi scan, adapter power, ports, system | **Tools → Local Bridge** |
| Saved Wi-Fi passwords | **Tools → Saved Wi-Fi Passwords** → Approve |
| Sign-in / 802.1X / corporate networks | **Tools → Sign-in / 802.1X Profile** (EAP method, stored identity, PSK) |
| "This Wi-Fi wants me to log in" | **Tools → Captive Portal Check** (returns the portal URL) |
| One-click VPN | **🔐 Connect VPN on My PC** → **Approve** the card |
| Everything that ran | **Audit Trail** (SQLite at `daemon/audit.db`) |

VPN needs an elevated shell (Administrator on Windows, `sudo` on macOS/Linux) because it creates a network tunnel.

**Approvals:** anything that changes your PC returns `requiresApproval` from the daemon and renders an **Approve & Run / Reject** card. The daemon refuses to execute it until your approval arrives — buttons work in both the Tools panel and the AI chat.

**Wi-Fi passwords:** Windows needs the daemon running **as Administrator** for `netsh wlan show profile … key=clear`; macOS may ask for Keychain access; Linux needs `sudo` to read `/etc/NetworkManager/system-connections`.

---

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `The argument 'scripts\activate.ps1' ... does not exist` | You cloned `main`. Do a `git checkout arena/918f92fd-whitty-hybrid` (Step 0) |
| `python` not recognised | Install Python 3 from python.org and tick **Add python.exe to PATH**, then reopen PowerShell |
| `running scripts is disabled on this system` | You dropped `-ExecutionPolicy Bypass`, or run `Unblock-File .\scripts\activate.ps1` |
| `○ Daemon Offline` in the app | Daemon stopped, or the quick-tunnel URL changed — re-run and re-paste |
| `401 Invalid bridge token` | Daemon token ≠ Vercel token. Use exactly `b6b8d9818bd3791d4903a7b9e3a723ec` and restart |
| Tunnel URL printed but Save & Test fails | Only `trycloudflare.com`, `ngrok`, `*.ts.net` and localhost are allowed — re-copy the full `https://` URL |
| `pip install` fails behind a firewall | `set HTTPS_PROXY=http://host:port` then rerun |
| `Building wheel for pydantic-core ... error: interpreter version (3.14) is newer than PyO3's maximum supported version (3.13)` | Fixed in the repo — `git pull` and rerun. Cause: old hard pins had no 3.14 wheel so pip compiled from Rust. If it still happens, use Python 3.12/3.13: `py -3.12 -m venv .venv` then `.\daemon\.venv\Scripts\python.exe -m pip install -r daemon\requirements.txt` |
| Any "failed building wheel" / maturin / cargo error | Your Python is newer than the published wheels. Install 3.12 or 3.13 and/or set `$env:WHITTY_PYTHON="C:\Python312\python.exe"` |
| `.venv` created by a different Python | The launcher now detects this and rebuilds it automatically |
| `failed to locate pyvenv.cfg: The system cannot find the file specified` | The `.venv` was half-deleted earlier. The launcher now detects a missing `pyvenv.cfg`/`python.exe` and rebuilds it (falling back to `.venv2` if the files are locked) |
| `Remove-Item … .venv\Lib\site-packages\psutil\_psutil_windows.pyd: Access to the path is denied` | A daemon is still running and holding the `.dll`/`.pyd` files. Stop it first: `Get-Process python,pythonw -EA SilentlyContinue | Stop-Process -Force` — or simply skip deleting `.venv`; the launcher repairs it in place |
| `a daemon is already answering on :8765` | Expected when one is already running; the launcher leaves it alone instead of starting a duplicate |
| VPN: "WireGuard not installed" | The daemon auto-installs it; if that fails install from wireguard.com and retry |
| VPN connect hangs / no public IP | Restart the shell as Administrator / `sudo` |

---

## Keep the daemon running without a terminal

Close the terminal and the daemon dies with it. Install it as a background service instead:

**Windows** (Scheduled Task, no console window, starts at logon, runs elevated so WireGuard + `netsh key=clear` work):
```powershell
notepad .\daemon\.env      # one line:  BRIDGE_TOKEN=b6b8d9818bd3791d4903a7b9e3a723ec
.\scripts\install-service.ps1 -StartNow
```
Manage: `Start-ScheduledTask -TaskName WhittyHybridDaemon` / `Stop-ScheduledTask …` / `Unregister-ScheduledTask …`

**Linux** (systemd user service):
```bash
bash scripts/install-service.sh
journalctl --user -u whitty-daemon -f
```

### Task Scheduler needs admin (for the full tool set)

`Highest` privileges can only be registered from an **elevated** PowerShell - and they are what lets the daemon read Wi-Fi keys (`netsh ... key=clear`) and drive WireGuard. One command handles it:

```powershell
.\scripts\install-service.ps1 -StartNow -Elevate
```

Approve the UAC prompt; the elevated window installs the task and starts the daemon. Without elevation the script falls back to a normal-privilege task: the daemon still runs in the background, but password reveal and VPN actions will fail.

### The token is mandatory now

`daemon\main.py` reads `daemon\.env` itself and **refuses to start without `BRIDGE_TOKEN`** (it can reveal Wi-Fi passwords — an open daemon behind a public tunnel would be a real problem). One line is enough:

```powershell
"BRIDGE_TOKEN=b6b8d9818bd3791d4903a7b9e3a723ec" | Set-Content .\daemon\.env -Encoding ascii
```

It binds `127.0.0.1` by default; tunnels proxy to localhost, so nothing on your LAN can reach it. Set `BRIDGE_HOST=0.0.0.0` only if you really want that.

### Permanent URL (no terminal, no changing link)

Quick tunnels (`*.trycloudflare.com`) die with the window and change every restart. Install a real one instead:

```powershell
# easiest - no domain needed, gives https://<pc>.<tailnet>.ts.net
.\scripts\install-tunnel.ps1 -Mode tailscale

# or, if you own a domain on Cloudflare
.\scripts\install-tunnel.ps1 -Mode cloudflare -Hostname witty.mydomain.com
```

| Option | URL you get | Needs | Survives reboot |
|---|---|---|---|
| **Tailscale Funnel** | `https://<pc>.<tailnet>.ts.net` | Tailscale account (free) | ✅ runs as a Windows service |
| **Cloudflare named tunnel** | `https://witty.yourdomain.com` | domain on Cloudflare (free) | ✅ scheduled task, restarts on failure |
| quick tunnel | `https://random.trycloudflare.com` | nothing | ❌ dies with the window |

Remove it later with `.\scripts\install-tunnel.ps1 -Uninstall`.

> **Custom domain?** The app only talks to tunnel hosts it recognises (`*.trycloudflare.com`, `*.ngrok-free.app`, `*.ts.net`, localhost). For your own domain add it on Vercel → Settings → Environment Variables: `BRIDGE_ALLOWED_HOSTS=witty.mydomain.com` (comma-separated for several). Tailscale needs no extra config.

## Optional — your own VPN exit node (VPS)
```bash
scp scripts/deploy-vps.sh root@YOUR_VPS:/root/
ssh root@YOUR_VPS "bash /root/deploy-vps.sh"
```
Then in the VPN panel enter `YOUR_VPS_IP:51820` → **Generate** → **Apply to My PC**.

## Troubleshooting
| Daemon starts then stops / no `/health` | It now writes `daemon\daemon.log` (pythonw has no console). Read it, or run `daemon\.venv\Scripts\python.exe main.py --selftest` for token/port/import checks |

## Audit trail (Supabase)

The cloud copy of the trail lives in Postgres table `public.whitty_audit`. Apply
`supabase/migrations/20261114000000_whitty_audit.sql` once in the Supabase SQL
editor. **The GRANTs in that file are essential** - a table created with raw SQL
does not inherit Supabase's default grants, so `service_role` gets 403 on every
read and write and the trail silently stays empty.

Verify at any time:

```powershell
# backend, insert, read-back, last error
Invoke-RestMethod "https://whitty-hybrid.vercel.app/api/ai-status?audit=1" | ConvertTo-Json -Depth 5
```

`lastBackendError` should be `null` and `readBackTools` should contain
`__audit_probe__`.

## Wi-Fi passwords, vouchers and sign-in networks

- **Passwords come back empty unless the daemon is elevated.** Windows silently omits
  `Key Content` for a non-elevated process. `wifi_saved_passwords` now reports
  `elevated: false` plus a fix hint instead of showing a blank row, so this is
  diagnosable instead of mysterious. Reinstall the task elevated:
  `.\scripts\install-service.ps1 -StartNow -Elevate`
- **Profile names with spaces** ("TRUTH WIFI", "Kenya 1") previously returned nothing at
  all - netsh splits its own argument string on spaces, so the name must be quoted.
- **Voucher / captive portals**: `captive_portal_status` now classifies the gate as
  `voucher` (code bought via M-Pesa, scratch card or SMS), `credentials` (operator-issued
  username/password) or `terms` (just accept), and returns the portal URL, page title and
  form fields. `open_captive_portal` opens that page in your browser - it takes no
  arguments, so the URL is always the one we probed.
- **Joining a network**: `connect_wifi` (approval required) adds the profile if needed, joins,
  then immediately reports which sign-in gate you landed behind, so the flow is
  *connect → classify portal → open the page*. Joining an OPEN SSID is not authorisation:
  the hotspot still gates internet access behind its portal, and that gate belongs to the
  operator. Whitty has no MAC-spoofing or portal-bypass path on purpose.
- **Channel advice** is now computed from real overlap (only 1/6/11 are non-overlapping),
  weighted by signal strength, instead of just counting APs per channel.

## Restarting the daemon correctly

A `git pull` updates files but the running process keeps the old code in memory.
Use the script that proves it worked:

```powershell
.\scripts\restart-daemon.ps1
```

It stops the task, kills anything orphaned on port 8765, starts it again, then
prints `/health` - including `build`, `elevated` and the tool list. If `/health`
has no `build` field, the process answering is not the one that was started.

## When the tunnel is dead (no internet)

The cloud dashboard reaches your PC through a tunnel, and a tunnel needs
internet. If a hotspot has you gated, the dashboard cannot reach the daemon -
that is physics, not a bug. Use the console the daemon serves itself:

```
http://127.0.0.1:8765
```

Same token, works with the network unplugged: Network Doctor (score + ranked
fixes), connection state, portal detection + open button, and saved passwords.
The header of the cloud app links to it too.
