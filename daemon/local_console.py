"""Self-contained offline console served by the daemon on http://127.0.0.1:8765/.

The cloud dashboard reaches the daemon through a tunnel, which needs internet.
When the machine is stuck behind a voucher/hotspot gate the tunnel is dead, so
this page exists: no CDN, no external assets, works with the network unplugged.
The bridge token is never embedded - the page asks for it once and keeps it in
localStorage, exactly like the cloud app.
"""

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Whitty Hybrid - local console</title>
<style>
:root{--bg:#020617;--panel:#0f172a;--line:#1e293b;--txt:#e2e8f0;--dim:#94a3b8;--ok:#34d399;--warn:#fbbf24;--bad:#f87171;--accent:#38bdf8}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--txt);font:14px/1.5 system-ui,Segoe UI,Roboto,sans-serif}
header{display:flex;align-items:center;gap:12px;padding:14px 18px;border-bottom:1px solid var(--line)}
h1{font-size:16px;margin:0;letter-spacing:-.2px}
.pill{padding:3px 10px;border-radius:999px;font-size:11px;font-weight:700}
.on{background:#064e3b;color:var(--ok)}.off{background:#450a0a;color:var(--bad)}.unk{background:#1e293b;color:var(--dim)}
main{padding:16px;display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));max-width:1200px;margin:0 auto}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:14px}
.card h2{margin:0 0 8px;font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:var(--dim)}
.row{display:flex;justify-content:space-between;gap:10px;padding:3px 0;border-bottom:1px dashed #1e293b55}
.row:last-child{border:0}
.k{color:var(--dim)}
.v{font-weight:600;text-align:right;word-break:break-all}
button{background:var(--accent);color:#04121f;border:0;border-radius:9px;padding:8px 12px;font-weight:700;cursor:pointer;font-size:13px}
button.ghost{background:transparent;border:1px solid var(--line);color:var(--txt);font-weight:600}
button:disabled{opacity:.5;cursor:not-allowed}
.actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}
.verdict{margin-top:8px;padding:8px 10px;border-radius:10px;background:#0b1220;border-left:3px solid var(--accent);font-size:13px}
.finding{border-left:3px solid var(--line);padding:6px 10px;margin:8px 0;background:#0b1220;border-radius:8px}
.critical{border-color:var(--bad)}.warning{border-color:var(--warn)}.info{border-color:var(--accent)}
.finding b{display:block}.finding span{color:var(--dim);font-size:12px}
pre{background:#0b1220;border:1px solid var(--line);border-radius:10px;padding:10px;overflow:auto;max-height:220px;font-size:11px;color:#cbd5e1}
input[type=password],input[type=text]{background:#0b1220;border:1px solid var(--line);color:var(--txt);border-radius:9px;padding:8px 10px;width:100%;margin:8px 0}
table{width:100%;border-collapse:collapse;font-size:12px}
th{text-align:left;color:var(--dim);font-weight:600;padding:4px 6px;background:#0b1220}
td{padding:4px 6px;border-top:1px solid var(--line)}
code{font-family:ui-monospace,Consolas,monospace;color:#7dd3fc}
.score{font-size:34px;font-weight:800}
.hidden{display:none}
</style></head><body>
<header>
  <h1>Whitty <span style="color:var(--accent)">Hybrid</span> <span style="font-weight:400;color:var(--dim);font-size:12px">/ local console</span></h1>
  <span id="netPill" class="pill unk">checking...</span>
  <span id="build" style="color:#475569;font-size:11px"></span>
  <button class="ghost" style="margin-left:auto" onclick="resetToken()">change token</button>
</header>

<main>
  <div class="card" id="authCard">
    <h2>bridge token</h2>
    <p style="color:var(--dim);margin:0">Paste the same BRIDGE_TOKEN your cloud app uses. It stays in this browser only.</p>
    <input id="token" type="password" placeholder="BRIDGE_TOKEN"/>
    <div class="actions"><button onclick="saveToken()">Save and load</button></div>
  </div>

  <div class="card hidden" id="doctorCard">
    <h2>network doctor</h2>
    <div style="display:flex;align-items:baseline;gap:10px"><div class="score" id="score">--</div><div style="color:var(--dim)">/ 100</div>
      <button class="ghost" style="margin-left:auto" onclick="runDoctor()" id="doctorBtn">re-run</button></div>
    <div class="verdict" id="verdict">-</div>
    <div id="findings"></div>
  </div>

  <div class="card hidden" id="stateCard">
    <h2>connection</h2>
    <div id="stateRows"></div>
    <div class="actions">
      <button onclick="call('network_state')">refresh</button>
      <button class="ghost" onclick="call('scan_wifi')">scan Wi-Fi</button>
    </div>
    <div id="stateExtra"></div>
  </div>

  <div class="card hidden" id="portalCard">
    <h2>sign-in / voucher gate</h2>
    <div id="portalRows" style="color:var(--dim)">not checked yet</div>
    <div class="actions">
      <button onclick="checkPortal()">check portal</button>
      <button class="ghost" id="openPortal" onclick="openPortal()" disabled>open sign-in page</button>
    </div>
    <div id="portalAdvice"></div>
  </div>

  <div class="card hidden" id="wifiCard">
    <h2>saved networks</h2>
    <p style="color:var(--dim);margin:0 0 6px">Requires the daemon to be elevated, otherwise Windows withholds the keys.</p>
    <div class="actions"><button onclick="savedPasswords()" id="pwBtn">reveal passwords</button></div>
    <div id="wifiOut"></div>
  </div>
</main>

<script>
const $ = (id) => document.getElementById(id);
const TOKEN_KEY = "whitty.token";

function token(){ return localStorage.getItem(TOKEN_KEY) || ""; }
function saveToken(){
  const v = $("token").value.trim();
  if(!v) return;
  localStorage.setItem(TOKEN_KEY, v);
  boot();
}
function resetToken(){ localStorage.removeItem(TOKEN_KEY); location.reload(); }

async function api(path, opts={}){
  const res = await fetch(path, {...opts, headers:{...(opts.headers||{}), Authorization:`Bearer ${token()}`, "Content-Type":"application/json"}});
  if(res.status === 401) throw new Error("invalid token");
  const text = await res.text();
  try { return JSON.parse(text); } catch { return {raw:text}; }
}

async function call(tool, args={}, approved=false){
  const body = {tool, args};
  if(approved) body.approved = true;
  const out = await api("/execute", {method:"POST", body: JSON.stringify(body)});
  return out.result ?? out;
}

function rows(el, pairs){
  el.innerHTML = pairs.map(([k,v]) => `<div class="row"><span class="k">${k}</span><span class="v">${v ?? "-"}</span></div>`).join("");
}

async function boot(){
  if(!token()){ $("authCard").classList.remove("hidden"); return; }
  $("authCard").classList.add("hidden");
  ["doctorCard","stateCard","portalCard","wifiCard"].forEach(id => $(id).classList.remove("hidden"));
  try{
    const h = await api("/health");
    $("build").textContent = (h.build || "old build") + (h.elevated ? " - elevated" : " - NOT elevated");
  }catch(e){
    $("build").textContent = String(e.message||e);
    $("authCard").classList.remove("hidden");
    return;
  }
  await refreshState();
  await runDoctor();
  await checkPortal();
}

async function refreshState(){
  try{
    const s = await call("network_state");
    const online = s?.internet?.online;
    $("netPill").className = "pill " + (online ? "on" : "off");
    $("netPill").textContent = online ? "online" : "no internet";
    rows($("stateRows"), [
      ["SSID", s?.ssid ?? "-"],
      ["signal", s?.interface?.signal ?? "-"],
      ["local IP", s?.ip?.localIp ?? "-"],
      ["gateway", s?.ip?.gateway ?? "-"],
      ["DNS", (s?.ip?.dns||[]).join(", ") || "-"],
      ["TCP 53", s?.internet?.tcp53 ? "ok" : "blocked"],
      ["HTTP 204", s?.internet?.http204 ?? "-"],
    ]);
    $("stateExtra").innerHTML = s?.verdict ? `<div class="verdict">${s.verdict}</div>` : "";
    if(s?.portal?.behindSignInPage) renderPortal(s.portal);
  }catch(e){ $("stateRows").innerHTML = `<div class="verdict">${e.message}</div>`; }
}

async function runDoctor(){
  $("doctorBtn").disabled = true;
  try{
    const d = await call("network_doctor");
    $("score").textContent = d?.score ?? "--";
    $("score").style.color = (d?.score ?? 0) >= 80 ? "var(--ok)" : (d?.score ?? 0) >= 50 ? "var(--warn)" : "var(--bad)";
    $("verdict").textContent = d?.verdict || "-";
    $("findings").innerHTML = (d?.findings||[]).map(f =>
      `<div class="finding ${f.severity}"><b>${f.title}</b><span>${f.detail}</span><span style="color:#7dd3fc">${f.fix}</span></div>`).join("") || `<div class="finding info"><b>No problems found</b></div>`;
  }catch(e){ $("verdict").textContent = String(e.message||e); }
  $("doctorBtn").disabled = false;
}

function renderPortal(p){
  $("portalRows").innerHTML = [
    ["behind sign-in page", p.behindSignInPage ? "YES" : "no"],
    ["gate type", p.portalKind ?? "-"],
    ["portal url", p.portalUrl ? `<code>${p.portalUrl}</code>` : "-"],
    ["windows says", p.windowsSaysSignIn ? "sign-in required" : "ok"],
  ].map(([k,v]) => `<div class="row"><span class="k">${k}</span><span class="v">${v}</span></div>`).join("");
  $("portalAdvice").innerHTML = p.advice ? `<div class="verdict">${p.advice}</div>` : "";
  $("openPortal").disabled = !p.portalUrl;
}

async function checkPortal(){
  try{ renderPortal(await call("captive_portal_status")); }
  catch(e){ $("portalRows").textContent = String(e.message||e); }
}

async function openPortal(){
  $("openPortal").disabled = true;
  try{ const r = await call("open_captive_portal"); $("portalAdvice").innerHTML = `<div class="verdict">${r.message || r.error || "done"}</div>`; }
  catch(e){ $("portalAdvice").textContent = String(e.message||e); }
  $("openPortal").disabled = false;
}

async function savedPasswords(){
  $("pwBtn").disabled = true;
  try{
    const r = await call("wifi_saved_passwords", {}, true);
    const nets = r?.networks || [];
    const hint = r?.hint ? `<div class="verdict">${r.hint}</div>` : "";
    $("wifiOut").innerHTML = hint + `<table><tr><th>SSID</th><th>Password</th><th>Security</th></tr>` +
      nets.map(n => `<tr><td>${n.ssid}</td><td><code>${n.password ?? "-"}</code></td><td>${n.auth ?? "-"}${n.cipher ? " / " + n.cipher : ""}</td></tr>`).join("") + `</table>`;
  }catch(e){ $("wifiOut").innerHTML = `<div class="verdict">${e.message}</div>`; }
  $("pwBtn").disabled = false;
}

boot();
</script></body></html>
"""
