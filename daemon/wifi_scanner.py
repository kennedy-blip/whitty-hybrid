"""Wi-Fi environment & interference auditing — decrypts full scan details."""
import subprocess, platform, re, json, time, os

def _run(cmd, timeout=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout + r.stderr
    except Exception as e:
        return f"ERROR: {e}"


def _is_admin():
    """True when this process can read Wi-Fi keys (Windows hides them otherwise)."""
    try:
        if platform.system() == "Windows":
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        return os.geteuid() == 0
    except Exception:
        return False


def _profile_arg(name):
    """netsh parses its OWN argument string and splits on spaces, so a profile
    called "TRUTH WIFI" (or "Kenya 1", "FAST Wi-Fi"...) must be quoted or netsh
    silently returns nothing and every password comes back empty."""
    clean = str(name).replace('"', "")
    return f'name="{clean}"'


def _parse_profile_output(out):
    """Pull Key Content / Authentication / Cipher out of `netsh wlan show profile`."""
    info = {"password": None, "auth": None, "cipher": None, "keyType": None, "raw": out[:400]}
    for line in out.splitlines():
        low = line.strip()
        if not low or ":" not in low:
            continue
        key = low.split(":", 1)[0].strip().lower()
        val = low.split(":", 1)[1].strip()
        if not val:
            continue
        if key.startswith("key content") and info["password"] is None:
            info["password"] = val
        elif key == "authentication":
            info["auth"] = val
        elif key.startswith("cipher"):
            info["cipher"] = val
        elif key.startswith("security key"):
            info["keyType"] = val
    return info


def scan_wifi():
    os_name = platform.system()
    if os_name == "Windows":
        return _scan_windows()
    elif os_name == "Darwin":
        return _scan_macos()
    else:
        return _scan_linux()

def _scan_windows():
    # netsh wlan show networks mode=bssid — full BSSID, channel, signal, auth, radio type
    out = _run(["netsh", "wlan", "show", "networks", "mode=bssid"])
    networks = []
    current = None
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("SSID ") and ":" in line:
            if current: networks.append(current)
            current = {"ssid": line.split(":", 1)[1].strip(), "bssids": []}
        elif line.startswith("BSSID ") and current is not None:
            current["bssids"].append({"bssid": line.split(":", 1)[1].strip()})
        elif current and current["bssids"]:
            b = current["bssids"][-1]
            if line.startswith("Signal"): b["signal"] = line.split(":", 1)[1].strip()
            elif line.startswith("Channel"): b["channel"] = line.split(":", 1)[1].strip()
            elif line.startswith("Radio type"): b["radioType"] = line.split(":", 1)[1].strip()
            elif line.startswith("Authentication"): b["auth"] = line.split(":", 1)[1].strip()
            elif line.startswith("Basic rates"): b["basicRates"] = line.split(":", 1)[1].strip()
            elif line.startswith("Other rates"): b["otherRates"] = line.split(":", 1)[1].strip()
    if current: networks.append(current)
    # Channel congestion analysis
    chan_counts = {}
    for n in networks:
        for b in n.get("bssids", []):
            ch = b.get("channel", "?")
            chan_counts[ch] = chan_counts.get(ch, 0) + 1
    congested = sorted(chan_counts.items(), key=lambda x: -x[1])[:3]
    advice = _channel_advice(networks)
    return {"platform": "Windows", "networks": networks, "totalNetworks": len(networks),
            "channelCongestion": [{"channel": k, "apCount": v} for k, v in congested],
            "channelAdvice": advice,
            "recommendation": advice.get("recommendation") or _recommend(congested)}

def _scan_macos():
    out = _run(["/System/Library/PrivateFrameworks/Apple80211.framework/Versions/Current/Resources/airport", "-s"])
    rows = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 4:
            rows.append({"ssid": parts[0], "bssid": parts[1] if len(parts) > 1 else "", "signal": parts[2] if len(parts) > 2 else "", "channel": parts[3] if len(parts) > 3 else ""})
    return {"platform": "macOS", "networks": rows, "totalNetworks": len(rows)}

def _scan_linux():
    out = _run(["iw", "dev", "scan"])
    networks, cur = [], None
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("BSS ") and cur: networks.append(cur); cur = {"bssid": line.split()[1]}
        elif line.startswith("BSS "): cur = {"bssid": line.split()[1]}
        elif cur is not None:
            if line.startswith("SSID:"): cur["ssid"] = line.split(":", 1)[1].strip()
            elif line.startswith("signal:"): cur["signal"] = line.split(":", 1)[1].strip()
            elif line.startswith("freq:"): cur["freq"] = line.split(":", 1)[1].strip()
            elif line.startswith("DS Parameter set: channel"): cur["channel"] = line.split()[-1]
    if cur: networks.append(cur)
    return {"platform": "Linux", "networks": networks, "totalNetworks": len(networks)}

NON_OVERLAP_24 = (1, 6, 11)

# 2.4GHz channels overlap far more than the "AP count per channel" view suggests:
# a neighbour on channel 1 ruins channel 2 as well. Weight by distance.
_OVERLAP_WEIGHT = {0: 1.0, 1: 0.6, 2: 0.4, 3: 0.2, 4: 0.1}


def _signal_pct(value):
    """'82%' -> 0.82 ; missing -> 0.5 (treat unknown as a middling neighbour)."""
    try:
        if isinstance(value, str) and value.strip().endswith("%"):
            return max(0.0, min(1.0, float(value.strip().rstrip("%")) / 100.0))
        if isinstance(value, (int, float)):
            return max(0.0, min(1.0, float(value) / 100.0))
    except Exception:
        pass
    return 0.5


def _channel_advice(networks):
    """Score every 2.4GHz channel against real overlap, not just raw AP counts."""
    aps = []          # (channel, weight, ssid)
    for n in networks:
        for b in n.get("bssids", []) or []:
            try:
                ch = int(str(b.get("channel", "")).strip())
            except Exception:
                continue
            aps.append((ch, _signal_pct(b.get("signal")), n.get("ssid", "")))

    by_channel = {}
    for ch, weight, ssid in aps:
        if ch <= 14:
            entry = by_channel.setdefault(ch, {"channel": ch, "apCount": 0, "ssids": []})
            entry["apCount"] += 1
            if ssid and ssid not in entry["ssids"]:
                entry["ssids"].append(ssid)

    scores = {}
    for cand in range(1, 15):
        cost = 0.0
        for ch, weight, _ssid in aps:
            dist = abs(ch - cand)
            if dist <= 4:
                cost += weight * _OVERLAP_WEIGHT.get(dist, 0.0)
        scores[cand] = round(cost, 2)

    best = None
    if scores:
        candidates = [(c, scores[c]) for c in NON_OVERLAP_24 if c in scores or scores]
        candidates = [(c, scores.get(c, 0.0)) for c in NON_OVERLAP_24]
        candidates.sort(key=lambda t: t[1])
        best = candidates[0]

    five = sorted({ch for ch, _w, _s in aps if ch >= 32})
    worst = max(by_channel.values(), key=lambda e: e["apCount"], default=None)

    advice = {
        "perChannel": sorted(by_channel.values(), key=lambda e: -e["apCount"]),
        "interferenceScores": {str(k): v for k, v in sorted(scores.items()) if v > 0},
        "recommended24": best[0] if best else None,
        "recommendedScore": best[1] if best else None,
        "avoid": [worst["channel"]] if worst and worst["apCount"] > 1 else [],
        "fiveGhzInRange": five,
        "fiveGhzHint": (
            "5GHz channels are in range (" + ", ".join(str(c) for c in five) + ") - prefer 36/40/44/48 or 149/153/157/161 for less interference."
            if five else
            "No 5GHz beacons seen; if your router supports it, enabling 5GHz gives you far cleaner spectrum."
        ),
        "rules": "2.4GHz only has three non-overlapping channels: 1, 6 and 11. Anything between them (2-5, 7-10, 12-13) overlaps both neighbours.",
    }
    if best:
        advice["recommendation"] = (
            f"Use channel {best[0]} (interference score {best[1]:.2f} - lower is better)."
            + (f" Channel {worst['channel']} carries the most APs ({worst['apCount']})." if worst and worst["apCount"] > 1 else "")
            + " Stick to 1, 6 or 11 - channels 7 and 13 overlap their neighbours and are worse than they look."
        )
    else:
        advice["recommendation"] = "No 2.4GHz channel data available."
    return advice


def _recommend(congested):
    if not congested:
        return "No congestion data available."
    top, count = congested[0]
    return f"Channel {top} carries the most APs ({count}). Use channel 1, 6 or 11 only - the in-between channels overlap both neighbours."

def adapter_power_status():
    """Detect aggressive OS power-saving on the wireless adapter."""
    os_name = platform.system()
    if os_name == "Windows":
        out = _run(["powershell", "-Command",
            "Get-NetAdapter | Where-Object MediaType -eq '802.11' | Select-Object Name,Status,LinkSpeed | ConvertTo-Json -Compress"])
        try: adapters = json.loads(out) if out.strip() else []
        except Exception: adapters = [{"raw": out}]
        # Power management setting
        pm = _run(["powershell", "-Command",
            "Get-NetAdapterAdvancedProperty -Name '*' -RegistryKeyword '*Save*','*Power*' -ErrorAction SilentlyContinue | Select-Object Name,DisplayValue | ConvertTo-Json -Compress"])
        return {"platform": "Windows", "adapters": adapters, "powerSettingsRaw": pm[:2000],
                "aggressiveSleepDetected": "Save" in pm or "Power" in pm,
                "hint": "Disable 'Allow the computer to turn off this device to save power' in Device Manager > Wi-Fi Adapter > Power Management."}
    elif os_name == "Linux":
        out = _run(["iwconfig"])
        return {"platform": "Linux", "iwconfig": out[:3000],
                "hint": "Check 'iw dev wlan0 set power_save off' and NetworkManager wifi.powersave."}
    else:
        return {"platform": os_name, "hint": "Check System Settings > Wi-Fi > Advanced > Disable power saving."}

def disable_adapter_sleep():
    """Mutating: disable aggressive power saving (requires approval in UI)."""
    os_name = platform.system()
    if os_name == "Windows":
        out = _run(["powershell", "-Command",
            "Disable-NetAdapterPowerSaving -Name '*' -ErrorAction SilentlyContinue; 'done'"])
        return {"ok": True, "output": out, "note": "Power saving disabled via Disable-NetAdapterPowerSaving. Reboot adapter if drops persist."}
    elif os_name == "Linux":
        out = _run(["bash", "-c", "iw dev wlan0 set power_save off 2>&1; iwconfig wlan0 power off 2>&1"])
        return {"ok": True, "output": out}
    return {"ok": False, "error": f"Unsupported platform: {os_name}"}


KEY_RE = re.compile(r"Key Content\s*:\s*(.+)", re.IGNORECASE)
PROFILE_RE = re.compile(r"^\s*(?:All User Profile|Profile)\s*:\s*(.+?)\s*$", re.IGNORECASE)


def saved_passwords():
    """Sensitive/mutating: read saved Wi-Fi profiles back out of the OS key store.

    Windows : netsh wlan show profile name="X" key=clear  -> "Key Content"
    macOS   : security find-generic-password -wa "<SSID>" (may prompt for keychain access)
    Linux   : /etc/NetworkManager/system-connections/*.nmconnection (needs root)

    Requires human approval in the UI because it exposes real credentials.
    """
    os_name = platform.system()
    if os_name == "Windows":
        return _saved_windows()
    if os_name == "Darwin":
        return _saved_macos()
    return _saved_linux()


def _saved_windows():
    listing = _run(["netsh", "wlan", "show", "profiles"])
    names, seen = [], set()
    for line in listing.splitlines():
        m = PROFILE_RE.match(line)
        if m:
            name = m.group(1).strip()
            if name and name.lower() not in seen:
                seen.add(name.lower())
                names.append(name)

    admin = _is_admin()
    networks = []
    for name in names:
        # NOTE: the quotes are part of the argument netsh receives - without them
        # a profile name containing a space makes netsh return an empty result
        # and every key looks missing.
        out = _run(["netsh", "wlan", "show", "profile", _profile_arg(name), "key=clear"])
        info = _parse_profile_output(out)
        auth = info["auth"]
        cipher = info["cipher"]
        password = info["password"]
        is_open = (auth or "").lower().startswith("open")
        bad_call = bool(out.strip().lower().startswith("error")) or ("parameter is incorrect" in out.lower())
        note = None
        if password is None:
            if bad_call:
                note = f"netsh rejected the profile name ({name!r}); profile details unavailable"
            elif is_open:
                note = "open network - no password; it may use a voucher or sign-in page"
            elif not admin:
                note = "Windows hides this key from a non-elevated process - restart the daemon as Administrator"
        networks.append({
            "ssid": name,
            "password": password,
            "auth": auth,
            "cipher": cipher,
            "keyType": info["keyType"],
            "open": is_open,
            "note": note,
        })
    hidden = [n["ssid"] for n in networks if n["password"] is None and not n["open"]]
    return {
        "platform": "Windows",
        "elevated": admin,
        "count": len(networks),
        "passwordsRead": sum(1 for n in networks if n["password"]),
        "networks": networks,
        "hint": (None if admin else "The daemon is NOT elevated, so Windows withholds saved keys. Reinstall it elevated: .\\scripts\\install-service.ps1 -StartNow -Elevate"),
        "hiddenKeys": hidden,
        "warning": "These are real saved credentials. Nothing is stored by Whitty; only the local audit log records that this tool ran.",
    }


def _saved_macos():
    listing = _run(["/usr/sbin/networksetup", "-listpreferredwirelessnetworks", "en0"])
    names = [l.strip() for l in listing.splitlines()[1:] if l.strip()]
    networks = []
    for name in names:
        pw = _run(["/usr/bin/security", "find-generic-password", "-D", "AirPort network password", "-a", name, "-w"]).strip()
        networks.append({"ssid": name, "password": pw or None,
                         "note": None if pw else "keychain denied or not saved - allow access when macOS prompts"})
    return {"platform": "macOS", "count": len(networks), "networks": networks,
            "warning": "These are real saved credentials from your keychain."}


def _saved_linux():
    import glob
    entries = []
    for path in glob.glob("/etc/NetworkManager/system-connections/*"):
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                text = fh.read()
        except PermissionError:
            entries.append({"file": path, "error": "permission denied - run the daemon with sudo"})
            continue
        except Exception as exc:
            entries.append({"file": path, "error": str(exc)})
            continue
        ssid = psk = None
        for line in text.splitlines():
            if line.startswith("ssid="):
                ssid = line.split("=", 1)[1].strip()
            elif line.startswith("psk="):
                psk = line.split("=", 1)[1].strip()
        entries.append({"ssid": ssid or path.rsplit("/", 1)[-1], "password": psk,
                        "note": None if psk else "enterprise/open network or no stored PSK"})
    return {"platform": "Linux", "count": len(entries), "networks": entries,
            "warning": "These are real saved credentials."}


# ---------------------------------------------------------------------------
# Saved profile deep-dive: enterprise / 802.1X / captive-portal networks.
# These are the ones where a plain PSK is not the whole story: they either
# need an identity+password, a certificate, or a browser sign-in page.
# ---------------------------------------------------------------------------
EAP_TYPES = {
    "13": "EAP-TLS (certificate)", "18": "EAP-SIM", "21": "EAP-TTLS", "23": "EAP-AKA",
    "25": "PEAP (username + password)", "43": "EAP-FAST", "50": "EAP-AKA'",
}
WLAN_PROFILE_DIRS = [
    r"C:\ProgramData\Microsoft\Wlansvc\Profiles\Interfaces",
]


def _parse_profile_xml(path):
    """Best-effort extraction from a Wlansvc profile XML (no dependencies)."""
    import xml.etree.ElementTree as ET
    try:
        root = ET.parse(path).getroot()
    except Exception as exc:
        return {"error": str(exc)}

    def text(node, tag):
        el = node.find(tag)
        return (el.text or "").strip() if el is not None and el.text else None

    ns = {"w": "http://www.microsoft.com/networking/WLAN/profile/v1",
          "w3": "http://www.microsoft.com/networking/WLAN/profile/v3",
          "e": "http://www.microsoft.com/networking/OneX/v1"}

    def find_any(tags):
        for t in tags:
            el = root.find(t, ns)
            if el is not None:
                return el
        return None

    ssid_el = root.find("w:SSIDConfig/w:SSID/w:name", ns)
    auth_el = root.find("w:MSM/w:security/w:authEncryption/w:authentication", ns)
    enc_el = root.find("w:MSM/w:security/w:authEncryption/w:encryption", ns)
    onex = root.find("w:MSM/w:security/w:OneX", ns)
    eap = root.find(".//w:EAPConfig", ns)

    eap_type = eap_method = None
    if eap is not None:
        eap_type = text(eap, "w:EAPMethod/w:Type") or eap.findtext(".//{*}Type")
        m = {}
        for el in eap.iter():
            tag = el.tag.split("}")[-1]
            if tag in ("Type", "VendorId", "AuthorId") and el.text:
                m.setdefault(tag, el.text.strip())
        eap_type = eap_type or m.get("Type")
        eap_method = EAP_TYPES.get(str(eap_type), f"EAP type {eap_type}" if eap_type else None)

    eap_user = None
    for el in root.iter():
        tag = el.tag.split("}")[-1].lower()
        if tag in ("username", "user", "identity", "alternateidentity") and el.text and el.text.strip():
            eap_user = el.text.strip()
            break

    key_material = None
    for el in root.iter():
        if el.tag.split("}")[-1] == "keyMaterial" and el.text:
            key_material = el.text.strip()
            break

    auth = text(auth_el, ".") if auth_el is not None else None
    enc = enc_el.text.strip() if enc_el is not None and enc_el.text else None
    auth = (auth_el.text or "").strip() if auth_el is not None and auth_el.text else auth

    security_mode = (
        "open" if (auth or "").lower() == "open"
        else "enterprise/802.1X" if onex is not None or (auth or "").upper() in ("WPA2-ENTERPRISE", "WPA3-ENTERPRISE")
        else "personal/PSK"
    )

    return {
        "ssid": (ssid_el.text or "").strip() if ssid_el is not None and ssid_el.text else None,
        "authentication": auth,
        "encryption": enc,
        "securityMode": security_mode,
        "requiresSignIn": security_mode != "personal/PSK",
        "oneXEnabled": onex is not None,
        "eapType": eap_type,
        "eapMethod": eap_method,
        "identity": eap_user,
        "keyMaterial": key_material,
        "profileFile": path,
    }


def wifi_profile_details(ssid=None):
    """Sensitive (mutating): deep profile for one or all saved networks.

    Reports what kind of sign-in a network needs and everything the OS will
    hand over: PSK, 802.1X/EAP method, stored identity, and whether the next
    connection will open a captive portal instead of just using a key.
    """
    os_name = platform.system()
    if os_name == "Windows":
        return _profile_details_windows(ssid)
    if os_name == "Darwin":
        base = _saved_macos()
        if ssid:
            base["networks"] = [n for n in base["networks"] if n["ssid"].lower() == ssid.lower()]
            base["count"] = len(base["networks"])
        for n in base["networks"]:
            n["securityMode"] = "personal/PSK (or open)" if n.get("password") else "unknown"
            n["requiresSignIn"] = False
        base["note"] = "macOS keeps 802.1X identities in the system keychain; check System Settings > Wi-Fi > Details > 802.1X."
        return base
    return _saved_linux()


def _profile_details_windows(ssid=None):
    import glob, os as _os
    profiles = []
    for base in WLAN_PROFILE_DIRS:
        for path in glob.glob(_os.path.join(base, "*", "*.xml")):
            info = _parse_profile_xml(path)
            if info.get("error"):
                info["ssid"] = _os.path.splitext(_os.path.basename(path))[0]
            info["ssid"] = info.get("ssid") or _os.path.splitext(_os.path.basename(path))[0]
            profiles.append(info)

    if not profiles:
        # No access to ProgramData (non-admin) — fall back to netsh summaries.
        return {"platform": "Windows", "profiles": [], "fallback": _saved_windows(),
                "note": "ProgramData profile XML not readable — run the daemon as Administrator for 802.1X/EAP detail."}

    if ssid:
        profiles = [p for p in profiles if (p.get("ssid") or "").lower() == ssid.lower()] or profiles

    for p in profiles:
        name = p.get("ssid")
        out = _run(["netsh", "wlan", "show", "profile", _profile_arg(name), "key=clear"])
        psk = None
        for line in out.splitlines():
            m = KEY_RE.search(line)
            if m:
                psk = m.group(1).strip()
                break
        p["password"] = psk or p.get("keyMaterial")
        p["hasStoredKey"] = bool(p["password"])
        if p.get("securityMode") == "enterprise/802.1X":
            p["note"] = (
                "802.1X network: the password lives in your identity provider, not in the profile. "
                "Windows stores an encrypted EAP blob that only your logged-in user can decrypt."
            )
        elif p.get("securityMode") == "open":
            p["note"] = "Open network — no key. If it redirects to a login page, use the Captive Portal check."
        p.pop("keyMaterial", None)

    return {
        "platform": "Windows",
        "count": len(profiles),
        "profiles": profiles,
        "summary": {
            "personal": sum(1 for p in profiles if p.get("securityMode") == "personal/PSK"),
            "enterprise": sum(1 for p in profiles if p.get("securityMode") == "enterprise/802.1X"),
            "openOrPortal": sum(1 for p in profiles if p.get("securityMode") == "open"),
        },
        "warning": "Real credentials. Whitty does not transmit them anywhere; only the audit log records that this ran.",
    }



# ---------------------------------------------------------------- captive portal
_VOUCHER_WORDS = ("voucher", "redeem", "access code", "scratch", "coupon", "token code",
                  "enter code", "enter your code", "top up", "top-up", "topup", "bundle",
                  "purchase", "subscribe", "subscription", "mpesa", "m-pesa", "pay now",
                  "buy ", "data plan", "hours", "minutes", "hotspot code")
_CRED_WORDS = ("username", "password", "sign in", "log in", "login", "member", "account")
_TERMS_WORDS = ("i agree", "terms", "accept", "continue", "captive")


def _analyze_portal_page(url, timeout=8):
    """Fetch the sign-in page and work out what kind of gate it is.

    Kenyan ISP hotspots (and most public Wi-Fi) hand out access through a
    voucher/code you buy and then type into this page, so say that explicitly
    instead of a generic 'sign in'."""
    import urllib.request, re, html

    out = {"url": url, "fetched": False, "kind": "unknown", "title": None,
           "fields": [], "matched": [], "keywords": {"voucher": [], "credentials": [], "terms": []}}
    if not url:
        return out
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) WhittyHybrid/1.0",
        "Accept": "text/html,application/xhtml+xml",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(200_000).decode("utf-8", "ignore")
    except Exception as exc:
        out["error"] = str(exc)
        return out

    out["fetched"] = True
    lower = raw.lower()
    m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.I | re.S)
    if m:
        out["title"] = html.unescape(re.sub(r"\s+", " ", m.group(1))).strip()[:120]

    fields = []
    for fm in re.finditer(r"<input[^>]+>", raw, re.I):
        tag = fm.group(0)
        nm = re.search(r'(?:name|id)\s*=\s*["\']([^"\']+)["\']', tag, re.I)
        ty = re.search(r'type\s*=\s*["\']([^"\']+)["\']', tag, re.I)
        if nm:
            fields.append({"name": nm.group(1)[:40], "type": (ty.group(1).lower() if ty else "text")})
    out["fields"] = fields[:25]

    for bucket, words in (("voucher", _VOUCHER_WORDS), ("credentials", _CRED_WORDS), ("terms", _TERMS_WORDS)):
        hits = [w for w in words if w in lower]
        out["keywords"][bucket] = hits
        out["matched"].extend(hits)

    field_names = " ".join(f["name"].lower() for f in fields)
    if out["keywords"]["voucher"] or re.search(r"voucher|code", field_names):
        out["kind"] = "voucher"
    elif out["keywords"]["credentials"] or any(f["type"] == "password" for f in fields):
        out["kind"] = "credentials"
    elif out["keywords"]["terms"]:
        out["kind"] = "terms"
    return out


def _windows_connectivity():
    """'NoTraffic' on IPv4 is Windows' own way of saying 'sign in required'."""
    if platform.system() != "Windows":
        return None
    out = _run(["powershell", "-NoProfile", "-Command",
                "(Get-NetConnectionProfile -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty IPv4Connectivity)"],
               timeout=12)
    val = (out or "").strip().splitlines()[0] if (out or "").strip() else None
    return val or None



# ---------------------------------------------------------------- connect / engage
def _xml_escape(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&apos;"))


def _current_ssid():
    if platform.system() == "Windows":
        out = _run(["netsh", "wlan", "show", "interfaces"])
        for line in out.splitlines():
            low = line.strip().lower()
            if low.startswith("ssid") and "bssid" not in low:
                val = line.split(":", 1)[1].strip()
                if val:
                    return val
    elif platform.system() == "Darwin":
        out = _run(["/usr/sbin/airport", "-I"])
        for line in out.splitlines():
            if " SSID:" in line:
                return line.split("SSID:", 1)[1].strip()
    else:
        out = (_run(["iwgetid", "-r"]) or "").strip()
        if out and not out.startswith("ERROR"):
            return out
    return None


def _known_profiles():
    out = _run(["netsh", "wlan", "show", "profiles"])
    names = []
    for line in out.splitlines():
        m = PROFILE_RE.match(line)
        if m:
            names.append(m.group(1).strip())
    return names


def _windows_add_profile(ssid, password=None):
    """Create a WLAN profile so netsh can connect to a network we never joined."""
    if password:
        security = (
            "<authEncryption><authentication>WPA2PSK</authentication><encryption>AES</encryption>"
            "<useOneX>false</useOneX></authEncryption>"
            "<sharedKey><keyType>passPhrase</keyType><protected>false</protected>"
            f"<keyMaterial>{_xml_escape(password)}</keyMaterial></sharedKey>"
        )
    else:
        security = (
            "<authEncryption><authentication>open</authentication><encryption>none</encryption>"
            "<useOneX>false</useOneX></authEncryption>"
        )
    xml = (
        '<?xml version="1.0"?>'
        '<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">'
        f"<name>{_xml_escape(ssid)}</name>"
        f"<SSIDConfig><SSID><name>{_xml_escape(ssid)}</name></SSID></SSIDConfig>"
        "<connectionType>ESS</connectionType><connectionMode>auto</connectionMode>"
        f"<MSM><security>{security}</security></MSM></WLANProfile>"
    )
    import tempfile
    fd, path = tempfile.mkstemp(suffix=".xml")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(xml)
        return _run(["netsh", "wlan", "add", "profile", f"filename={path}", "user=current"])
    finally:
        try:
            os.unlink(path)
        except Exception:
            pass



def _ip_state():
    """Local IP, default gateway and DNS for the active adapter."""
    out = _run(["ipconfig", "/all"]) if platform.system() == "Windows" else _run(["sh", "-c", "ip route; cat /etc/resolv.conf"])
    ip = None
    try:
        import socket
        sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sk.settimeout(0.5)
        sk.connect(("1.1.1.1", 53))
        ip = sk.getsockname()[0]
        sk.close()
    except Exception:
        pass
    def grab(pattern):
        m = re.search(pattern, out or "", re.I | re.M)
        return m.group(1).strip() if m else None
    return {
        "localIp": ip,
        "gateway": grab(r"Default Gateway[ .]*:\s*([0-9.]+)") or grab(r"default via ([0-9.]+)"),
        "dns": [d for d in re.findall(r"(?:DNS Servers|nameserver)[ .]*:\s*([0-9a-fA-F:.]+)", out or "")][:4],
    }


def _internet_check(timeout=4):
    """Two independent signals: raw TCP to a DNS resolver, then an HTTP 204 probe."""
    import socket, urllib.request
    tcp = False
    try:
        sk = socket.create_connection(("1.1.1.1", 53), timeout=timeout)
        sk.close()
        tcp = True
    except Exception:
        tcp = False
    http = None
    try:
        req = urllib.request.Request("http://connectivitycheck.gstatic.com/generate_204",
                                     headers={"User-Agent": "WhittyHybrid/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            http = resp.status
    except Exception as exc:
        http = getattr(exc, "code", None) or str(exc)[:80]
    return {"tcp53": tcp, "http204": http, "online": tcp and http == 204}


def network_state():
    """Read-only: what does the current connection actually look like, and is it online?

    This is the tool that answers 'the Wi-Fi says connected but nothing loads'."""
    iface = {}
    if platform.system() == "Windows":
        out = _run(["netsh", "wlan", "show", "interfaces"])
        for line in out.splitlines():
            if ":" not in line:
                continue
            k, v = line.split(":", 1)
            k, v = k.strip().lower(), v.strip()
            if k == "state":
                iface["state"] = v
            elif k == "ssid" and "ssid" not in iface:
                iface["ssid"] = v
            elif k == "signal":
                iface["signal"] = v
            elif k == "authentication":
                iface["authentication"] = v
            elif k == "receive rate (mbps)":
                iface["rxMbps"] = v
            elif k == "transmit rate (mbps)":
                iface["txMbps"] = v
        # is the radio even switched on?
        radio = _run(["netsh", "wlan", "show", "interfaces"])
        iface["radioOff"] = "hardware off" in radio.lower() or "software off" in radio.lower()
    else:
        iface["ssid"] = _current_ssid()

    ips = _ip_state()
    internet = _internet_check()
    result = {
        "platform": platform.system(),
        "interface": iface,
        "ssid": iface.get("ssid") or _current_ssid(),
        "ip": ips,
        "internet": internet,
        "elevated": _is_admin(),
    }
    if internet["online"]:
        result["verdict"] = "Online - internet reachable."
    else:
        portal = captive_portal_status()
        result["portal"] = {
            "behindSignInPage": portal.get("behindSignInPage"),
            "portalUrl": portal.get("portalUrl"),
            "portalKind": portal.get("portalKind"),
            "windowsSaysSignIn": portal.get("windowsSaysSignIn"),
        }
        if iface.get("radioOff"):
            result["verdict"] = "The Wi-Fi radio is switched OFF - turn Wi-Fi back on first."
        elif not ips.get("localIp"):
            result["verdict"] = "No IP address - DHCP did not complete. The hotspot may require its sign-in page before it hands out a lease."
        elif portal.get("behindSignInPage"):
            result["verdict"] = f"Connected but gated: complete the sign-in at {portal.get('portalUrl')}."
        elif not internet["tcp53"]:
            result["verdict"] = "Connected with an IP but no outbound path - the hotspot is blocking traffic until you authenticate."
        else:
            result["verdict"] = "TCP works but the HTTP probe failed - DNS or proxy filtering."
    return result


def connect_wifi(ssid, password=None):
    """Join a Wi-Fi network, then immediately report how its sign-in gate behaves.

    Public hotspots are OPEN at the radio layer - that is not authorisation. The
    internet access behind them is granted by a voucher/portal, so this tool
    connects and then tells you exactly which gate you landed behind. It does
    not and cannot bypass that gate.
    """
    ssid = (ssid or "").strip()
    if not ssid:
        return {"ok": False, "error": "ssid is required"}
    os_name = platform.system()
    before = _current_ssid()
    steps = []

    if os_name == "Windows":
        if ssid not in _known_profiles():
            steps.append({"addProfile": _windows_add_profile(ssid, password)[:200]})
        steps.append({"connect": _run(["netsh", "wlan", "connect", _profile_arg(ssid)])[:200]})
    elif os_name == "Darwin":
        cmd = ["/usr/sbin/networksetup", "-setairportnetwork", "en0", ssid]
        if password:
            cmd.append(password)
        steps.append({"connect": _run(cmd)[:200]})
    else:
        cmd = ["nmcli", "device", "wifi", "connect", ssid]
        if password:
            cmd += ["password", password]
        steps.append({"connect": _run(cmd)[:200]})

    for _ in range(8):
        time.sleep(1.5)
        if _current_ssid() == ssid:
            break
    if (os_name == "Windows") and (_current_ssid() or "").lower() != ssid.lower():
        # a second attempt with an explicit ssid= helps on adapters that ignore name= alone
        steps.append({"retry": _run(["netsh", "wlan", "connect", _profile_arg(ssid), f"ssid={ssid}"])[:200]})
        for _ in range(4):
            time.sleep(1.5)
            if (_current_ssid() or "").lower() == ssid.lower():
                break

    now = _current_ssid()
    joined = (now or "").lower() == ssid.lower()

    result = {
        "ok": joined,
        "ssid": ssid,
        "previousSsid": before,
        "joined": joined,
        "steps": steps,
        "rawNetsh": [v for st in steps for v in st.values()],
        "message": (
            f"Connected to '{ssid}'. Public hotspots are open at the radio layer, but internet access "
            "still goes through their sign-in page - checking that now."
            if joined else
            f"Could not join '{ssid}'. It may be out of range, hidden, or refuse clients (some hotspots "
            "require the operator's app or a captive page before they hand out an IP)."
        ),
    }
    if joined:
        state = network_state()
        auth = (state.get("interface") or {}).get("authentication")
        result["network"] = {
            "ip": state.get("ip"),
            "internet": state.get("internet"),
            "verdict": state.get("verdict"),
            "authentication": auth,
            "openNetwork": bool(auth and str(auth).lower().startswith("open")),
        }
        status = captive_portal_status()
        result["portal"] = {
            "behindSignInPage": status.get("behindSignInPage"),
            "portalUrl": status.get("portalUrl"),
            "portalKind": status.get("portalKind"),
            "windowsSaysSignIn": status.get("windowsSaysSignIn"),
            "advice": status.get("advice"),
        }
        result["nextAction"] = "open_captive_portal" if status.get("behindSignInPage") else None
    return result


def open_captive_portal():
    """Open the detected sign-in page in the default browser.

    Takes NO url argument on purpose: the URL always comes from our own probe,
    so the model can't be tricked into launching an arbitrary/phishing page."""
    import webbrowser
    status = captive_portal_status()
    url = status.get("portalUrl")
    if not url:
        return {"ok": False, "opened": None, "status": status,
                "message": "No captive portal detected on this connection - nothing to open."}
    opened = False
    try:
        opened = webbrowser.open(url, new=2)
    except Exception as exc:
        return {"ok": False, "opened": url, "error": str(exc), "status": status}
    return {"ok": True, "opened": url, "portalKind": status.get("portalKind"),
            "message": f"Opened the sign-in page in your default browser: {url}"}


def captive_portal_status():
    """Read-only: is the current connection stuck behind a sign-in page?"""
    import urllib.request, urllib.error, socket

    probes = [
        ("http://connectivitycheck.gstatic.com/generate_204", 204),
        ("http://captive.apple.com/hotspot-detect.html", 200),
        ("http://www.msftconnecttest.com/connecttest.txt", 200),
    ]

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    opener = urllib.request.build_opener(NoRedirect)
    results = []
    portal = None
    for url, expect in probes:
        entry = {"probe": url, "expected": expect}
        try:
            with opener.open(url, timeout=6) as resp:
                body = resp.read(200).decode("utf-8", "ignore")
                entry.update(status=resp.status, location=resp.headers.get("Location"), body=body[:120])
                if resp.status == expect:
                    entry["verdict"] = "clean"
                else:
                    entry["verdict"] = "portal"
                    portal = portal or resp.headers.get("Location") or url
        except urllib.error.HTTPError as exc:
            entry.update(status=exc.code, location=exc.headers.get("Location", "") if exc.headers else None,
                         verdict="portal")
            portal = portal or (exc.headers.get("Location") if exc.headers else None) or url
        except Exception as exc:
            entry.update(status=None, verdict="unreachable", error=str(exc))
        results.append(entry)

    # Which SSID are we on right now?
    current = None
    if platform.system() == "Windows":
        out = _run(["netsh", "wlan", "show", "interfaces"])
        for line in out.splitlines():
            if line.strip().lower().startswith("ssid") and "bssid" not in line.strip().lower():
                current = line.split(":", 1)[1].strip()
                break
    elif platform.system() == "Darwin":
        out = _run(["/usr/sbin/airport", "-I"])
        for line in out.splitlines():
            if " SSID:" in line:
                current = line.split("SSID:", 1)[1].strip()
    else:
        out = (_run(["iwgetid", "-r"]) or "").strip()
        current = out if out and not out.startswith("ERROR") else None

    behind = portal is not None
    reachable = any(r.get("verdict") in ("clean", "portal") for r in results)

    page = _analyze_portal_page(portal) if portal else None
    kind = (page or {}).get("kind") or ("portal" if behind else None)
    connectivity = _windows_connectivity()

    if behind:
        if kind == "voucher":
            advice = (
                f"'{current or 'This network'}' uses a voucher/code gate. Open {portal}, type the code you bought "
                "(scratch card, SMS, or the operator's portal), then submit. Vouchers are usually time- or data-limited, "
                "so note the expiry shown on the page. I can open the page for you with open_captive_portal."
            )
        elif kind == "credentials":
            advice = (
                f"'{current or 'This network'}' wants a username and password at {portal}. Use the credentials the operator "
                "issued you; if you never got any, the network needs an account/voucher purchase first."
            )
        elif kind == "terms":
            advice = (
                f"'{current or 'This network'}' only needs the terms/acceptable-use page accepted at {portal}."
            )
        else:
            advice = (
                f"'{current or 'This network'}' is behind a sign-in page at {portal}. Open it in a browser and complete "
                "whatever it asks for (voucher code, username/password, or an accept button)."
            )
    elif reachable:
        advice = "Internet reachable - no captive sign-in needed on this network."
    else:
        advice = (
            "No probe got an answer, so the state is unknown. If the hotspot shows a 'sign in to network' prompt, "
            "connect to it first (Windows usually offers the portal automatically), then ask me again."
        )

    return {
        "connectedSsid": current,
        "behindSignInPage": behind,
        "portalUrl": portal,
        "portalKind": kind,
        "portalPage": page,
        "signInRequired": behind,
        "windowsIPv4Connectivity": connectivity,
        "windowsSaysSignIn": (connectivity or "").lower() in ("notraffic", "none"),
        "probes": results,
        "advice": advice,
        "nextAction": ("open_captive_portal" if behind else None),
    }


# ---------------------------------------------------------------- network doctor
def network_doctor():
    """One call that diagnoses the current connection and returns a ranked fix plan.

    Designed for the worst case: you are on a hotspot with no internet, the cloud
    dashboard is unreachable, and you need answers from the machine itself.
    """
    state = network_state()
    portal = captive_portal_status()
    findings = []

    def add(severity, title, detail, fix):
        findings.append({"severity": severity, "title": title, "detail": detail, "fix": fix})

    iface = state.get("interface") or {}
    if iface.get("radioOff"):
        add("critical", "Wi-Fi radio is off", "The adapter is disabled in software or hardware.",
            "Turn Wi-Fi back on (Windows: Win+A, or 'netsh interface set interface Wi-Fi enable').")
    if not state.get("ip", {}).get("localIp"):
        add("critical", "No IP address", "DHCP did not complete, so nothing can reach the network.",
            "Reconnect; if it persists the hotspot is withholding a lease until you authenticate.")
    if portal.get("behindSignInPage"):
        kind = portal.get("portalKind")
        add("critical", f"Captive portal ({kind or 'sign-in'}) is blocking traffic",
            f"Portal: {portal.get('portalUrl')}", "Open the portal and complete the sign-in/voucher step (open_captive_portal).")
    elif not state.get("internet", {}).get("online"):
        if state.get("internet", {}).get("tcp53"):
            add("warning", "Traffic partially blocked", "TCP to a public resolver works but the HTTP probe fails.",
                "Likely a transparent proxy or DNS filter - try a different DNS (1.1.1.1 / 8.8.8.8).")
        else:
            add("critical", "No internet path", "Neither TCP nor HTTP leaves the machine.",
                "If the SSID is open, its operator still gates the internet behind a voucher. Connect and complete the portal.")

    power = adapter_power_status()
    raw_power = json.dumps(power).lower()
    if "power saving" in raw_power and ("enabled" in raw_power or "true" in raw_power):
        add("warning", "Adapter power saving enabled", "Windows may park the radio to save power, causing drops.",
            "Run disable_adapter_sleep (needs approval).")

    try:
        scan = scan_wifi()
        advice = scan.get("channelAdvice") or {}
        if advice.get("recommended24"):
            add("info", f"Channel advice: use {advice['recommended24']}",
                advice.get("recommendation", ""), "Change the router's 2.4GHz channel to 1, 6 or 11.")
    except Exception:
        pass

    critical = sum(1 for f in findings if f["severity"] == "critical")
    warning = sum(1 for f in findings if f["severity"] == "warning")
    score = max(0, 100 - critical * 40 - warning * 15)
    return {
        "score": score,
        "online": state.get("internet", {}).get("online"),
        "ssid": state.get("ssid"),
        "verdict": state.get("verdict"),
        "findings": findings,
        "state": {k: state.get(k) for k in ("ssid", "ip", "internet", "verdict")},
        "portal": {k: portal.get(k) for k in ("behindSignInPage", "portalUrl", "portalKind", "advice")},
        "nextAction": "open_captive_portal" if portal.get("behindSignInPage") else None,
    }
