"""
WireGuard VPN Manager — the one-click VPN for the connected PC.

Two modes:
  1. MESH (default): this PC becomes a WireGuard hub. The daemon generates
     server keys + per-device client configs (phone/laptop) so you can VPN
     INTO this machine from anywhere, and optionally route this PC's traffic
     through a VPS exit node.
  2. EXIT-NODE: apply a client config (from your VPS) on this PC with one
     click — wg-quick up wg0. Traffic is then tunneled through the VPS.

Requires wireguard-tools (wg, wg-quick). The manager auto-installs it where
possible (apt / brew / winget / choco) and reports clear instructions otherwise.
"""
import subprocess, platform, os, json, base64, struct, shutil, time

WG_DIR = os.path.join(os.path.dirname(__file__), "wg")
os.makedirs(WG_DIR, exist_ok=True)
SERVER_CONF = os.path.join(WG_DIR, "wg0-server.conf")
CLIENT_CONF = os.path.join(WG_DIR, "wg0-client.conf")
KEYS_FILE = os.path.join(WG_DIR, "keys.json")

def _run(cmd, timeout=60, shell=False):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, shell=shell)
        return {"ok": r.returncode == 0, "stdout": r.stdout, "stderr": r.stderr, "returncode": r.returncode}
    except Exception as e:
        return {"ok": False, "stdout": "", "stderr": str(e), "returncode": -1}


WG_EXE_CANDIDATES = [
    r"C:\Program Files\WireGuard\wg.exe",
    r"C:\Program Files (x86)\WireGuard\wg.exe",
]
WIREGUARD_GUI = [
    r"C:\Program Files\WireGuard\wireguard.exe",
    r"C:\Program Files (x86)\WireGuard\wireguard.exe",
]


def _wg_exe():
    """The WireGuard MSI does NOT put wg.exe on PATH - resolve it explicitly."""
    found = shutil.which("wg")
    if found:
        return found
    for path in WG_EXE_CANDIDATES:
        if os.path.exists(path):
            return path
    return None


def _wireguard_gui():
    for path in WIREGUARD_GUI:
        if os.path.exists(path):
            return path
    return None


def _tunnel_name(conf_path=None):
    """WireGuard on Windows names the service after the config file."""
    conf = conf_path or CLIENT_CONF
    return os.path.basename(conf)[:-5] if conf.endswith(".conf") else os.path.basename(conf)


def _windows_tunnel_state(name=None):
    """Ask Windows, not wg.exe, whether a tunnel exists and is running."""
    name = name or _tunnel_name()
    out = {"service": None, "running": False, "adapter": False}
    try:
        r = _run(["powershell", "-NoProfile", "-Command",
                  f"Get-Service -Name 'WireGuardTunnel${name}' -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Status"],
                 timeout=15)
        status_text = (r.get("stdout") or "").strip()
        if status_text:
            out["service"] = status_text
            out["running"] = status_text.lower().startswith("running")
    except Exception:
        pass
    try:
        r = _run(["powershell", "-NoProfile", "-Command",
                  f"Get-NetAdapter -Name '{name}' -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Status"],
                 timeout=15)
        text = (r.get("stdout") or "").strip()
        out["adapter"] = bool(text) and "up" in text.lower()
    except Exception:
        pass
    return out


def has_wireguard():
    return bool(_wg_exe()) or bool(_wireguard_gui())

def install_wireguard():
    os_name = platform.system()
    if has_wireguard():
        return {"ok": True, "alreadyInstalled": True}
    if os_name == "Linux":
        r = _run(["bash", "-c", "apt-get update -qq && apt-get install -y -qq wireguard-tools 2>&1 | tail -5"], timeout=180)
        return {"ok": has_wireguard(), "output": r["stdout"] + r["stderr"]}
    elif os_name == "Darwin":
        r = _run(["bash", "-c", "brew install wireguard-tools 2>&1 | tail -5"], timeout=180)
        return {"ok": has_wireguard(), "output": r["stdout"] + r["stderr"]}
    elif os_name == "Windows":
        if not shutil.which("winget"):
            # WinError 2 territory: winget is missing on older Windows builds.
            return {"ok": False, "wingetAvailable": False,
                    "output": "winget is not available on this PC",
                    "hint": "Install WireGuard from https://www.wireguard.com/install/ (the MSI), then press Connect again."}
        r = _run(["winget", "install", "--id", "WireGuard.WireGuard", "-e",
                  "--accept-source-agreements", "--accept-package-agreements"], timeout=180)
        found = has_wireguard()
        return {"ok": found, "wingetAvailable": True, "output": (r["stdout"] + r["stderr"])[-1500:],
                "hint": None if found else "winget could not install it. Download the MSI from https://www.wireguard.com/install/ and press Connect again."}
    return {"ok": False, "error": f"Unsupported platform: {os_name}"}

def _gen_keypair():
    """Generate X25519 keypair via wg genkey/pubkey (pure stdlib fallback)."""
    if has_wireguard():
        priv = subprocess.run(["wg", "genkey"], capture_output=True, text=True).stdout.strip()
        pub = subprocess.run(["wg", "pubkey"], input=priv, capture_output=True, text=True).stdout.strip()
        return priv, pub
    # Fallback: cryptography lib
    try:
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
        from cryptography.hazmat.primitives import serialization
        priv_obj = X25519PrivateKey.generate()
        priv = priv_obj.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
        pub = priv_obj.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        return base64.b64encode(priv).decode(), base64.b64encode(pub).decode()
    except ImportError:
        raise RuntimeError("WireGuard not installed and 'cryptography' lib missing. Install wireguard-tools first.")

def _load_keys():
    if os.path.exists(KEYS_FILE):
        with open(KEYS_FILE) as f: return json.load(f)
    return {}

def _save_keys(k):
    with open(KEYS_FILE, "w") as f: json.dump(k, f, indent=2)
    os.chmod(KEYS_FILE, 0o600)

def init_mesh(endpoint: str, client_name: str = "phone", client_ip: str = "10.8.0.2"):
    """Create server + first client config. Returns both configs + QR-ready payload."""
    server_priv, server_pub = _gen_keypair()
    client_priv, client_pub = _gen_keypair()
    server_conf = f"""[Interface]
PrivateKey = {server_priv}
Address = 10.8.0.1/24
ListenPort = 51820
PostUp = iptables -A FORWARD -i wg0 -j ACCEPT; iptables -t nat -A POSTROUTING -o eth0 -j MASQUERADE
PostDown = iptables -D FORWARD -i wg0 -j ACCEPT; iptables -t nat -D POSTROUTING -o eth0 -j MASQUERADE

[Peer]
# {client_name}
PublicKey = {client_pub}
AllowedIPs = {client_ip}/32
"""
    client_conf = f"""[Interface]
PrivateKey = {client_priv}
Address = {client_ip}/32
DNS = 1.1.1.1

[Peer]
PublicKey = {server_pub}
Endpoint = {endpoint}
AllowedIPs = 0.0.0.0/0
PersistentKeepalive = 25
"""
    with open(SERVER_CONF, "w") as f: f.write(server_conf)
    with open(CLIENT_CONF, "w") as f: f.write(client_conf)
    keys = _load_keys()
    keys.update({"server_pub": server_pub, "server_priv": server_priv, "client_pub": client_pub,
                 "client_priv": client_priv, "endpoint": endpoint, "client_ip": client_ip, "client_name": client_name})
    _save_keys(keys)
    return {"ok": True, "serverConf": server_conf, "clientConf": client_conf, "endpoint": endpoint,
            "hint": "Copy serverConf to your VPS/PC running WireGuard, or run this PC as the hub with 'connect'."}

def apply_client_config(config_text: str):
    """Write an exit-node client config and bring the tunnel up (one-click VPN)."""
    with open(CLIENT_CONF, "w") as f: f.write(config_text)
    return connect()

def connect():
    if not has_wireguard():
        inst = install_wireguard()
        if not inst.get("ok"):
            return {"ok": False, "error": "WireGuard not installed", "install": inst}
    os_name = platform.system()
    if os_name == "Windows":
        if not os.path.exists(CLIENT_CONF):
            return {"ok": False, "configured": False, "error": "No tunnel config on this PC yet",
                    "hint": "Paste an exit-node WireGuard config in the panel (or generate one), then press Connect. "
                            "Connect cannot build a tunnel out of nothing.",
                    "needsConfig": True}
        name = _tunnel_name()
        state = _windows_tunnel_state(name)
        if state["running"]:
            return {"ok": True, "alreadyUp": True, "tunnel": name, "state": state}

        # The Windows GUI ships wireguard.exe (service installer), NOT wg-quick.
        gui = _wireguard_gui()
        if gui:
            r = _run([gui, "/installtunnelservice", os.path.abspath(CLIENT_CONF)], timeout=60)
            text = (r.get("stdout", "") + r.get("stderr", "")).strip()
            for _ in range(6):
                time.sleep(1.5)
                state = _windows_tunnel_state(name)
                if state["running"]:
                    return {"ok": True, "tunnel": name, "state": state, "output": text[:400]}
            return {"ok": False, "error": "Tunnel service did not reach Running",
                    "tunnel": name, "state": state, "output": text[:400],
                    "hint": "Open WireGuard once to import the tunnel, or run this as Administrator."}

        wgq = shutil.which("wg-quick")
        if wgq:
            r = _run([wgq, "up", CLIENT_CONF], timeout=60)
            return {"ok": r["ok"], "output": (r["stdout"] + r["stderr"])[:400], "tunnel": name}

        return {"ok": False, "error": "WireGuard is installed but neither wireguard.exe nor wg-quick was found",
                "hint": "Reinstall WireGuard from wireguard.com/install."}
    else:
        r = _run(["wg-quick", "up", CLIENT_CONF], timeout=30)
        return {"ok": r["ok"], "output": r["stdout"] + r["stderr"]}

def disconnect():
    os_name = platform.system()
    if os_name == "Windows":
        name = _tunnel_name()
        gui = _wireguard_gui()
        if gui:
            r = _run([gui, "/uninstalltunnelservice", name], timeout=60)
            return {"ok": True, "tunnel": name, "output": (r.get("stdout", "") + r.get("stderr", ""))[:400]}
        wgq = shutil.which("wg-quick")
        if wgq:
            r = _run([wgq, "down", CLIENT_CONF], timeout=30)
            return {"ok": r["ok"], "output": (r["stdout"] + r["stderr"])[:400]}
        return {"ok": False, "error": "WireGuard tools not found"}
    r = _run(["wg-quick", "down", CLIENT_CONF], timeout=30)
    return {"ok": r["ok"], "output": r["stdout"] + r["stderr"]}

def status():
    os_name = platform.system()
    wg = _wg_exe()
    r = _run([wg, "show"], timeout=10) if wg else {"ok": False, "stdout": "", "stderr": "wg.exe not found"}
    up = bool(r["ok"] and (r["stdout"] or "").strip())
    windows_state = None
    if os_name == "Windows":
        windows_state = _windows_tunnel_state()
        # wg.exe is often absent/not on PATH; the service + adapter are the truth.
        up = up or windows_state["running"] or windows_state["adapter"]
    # Public IP check to prove the tunnel works
    pub_ip = None
    if up:
        try:
            import urllib.request
            pub_ip = urllib.request.urlopen("https://ifconfig.me/ip", timeout=8).read().decode().strip()
        except Exception:
            pass
    return {
        "wireguardInstalled": has_wireguard(),
        "tunnelUp": up,
        "wgAvailable": bool(wg),
        "windowsTunnel": windows_state,
        "tunnelName": _tunnel_name(),
        "wgShow": (r["stdout"] or "")[:2000],
        "wgError": (r.get("stderr") or "")[:300] if not r["ok"] else None,
        "publicIp": pub_ip,
        "hasServerConf": os.path.exists(SERVER_CONF),
        "hasClientConf": os.path.exists(CLIENT_CONF),
    }

def kill_switch(enable: bool):
    """Block non-VPN traffic via firewall (Linux iptables / Windows firewall)."""
    os_name = platform.system()
    if os_name == "Linux":
        if enable:
            r = _run(["bash", "-c", "iptables -P OUTPUT DROP; iptables -A OUTPUT -o wg0 -j ACCEPT; iptables -A OUTPUT -o lo -j ACCEPT"], timeout=15)
        else:
            r = _run(["bash", "-c", "iptables -P OUTPUT ACCEPT"], timeout=15)
        return {"ok": r["ok"], "output": r["stdout"] + r["stderr"]}
    return {"ok": False, "error": "Kill switch supported on Linux in this build; use your OS firewall on other platforms."}
