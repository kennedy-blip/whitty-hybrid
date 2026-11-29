"use client";
import { useEffect, useState } from "react";
import { bfetch } from "@/lib/bridge-client";

export default function VpnPanel() {
  const [status, setStatus] = useState<any>(null);
  const [endpoint, setEndpoint] = useState("");
  const [generated, setGenerated] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [guard, setGuard] = useState<any>(null);
  const [diag, setDiag] = useState<any>(null);
  const [paste, setPaste] = useState("");

  async function refreshGuard() {
    try { const r = await bfetch("/api/vpn/guard"); setGuard(await r.json()); } catch {}
    try { const r = await bfetch("/api/bridge/diagnose"); setDiag(await r.json()); } catch {}
  }

  async function refresh() {
    try { const r = await bfetch("/api/vpn/status"); setStatus(await r.json()); } catch {}
  }
  useEffect(() => {
    refresh(); refreshGuard();
    const i = setInterval(() => { refresh(); refreshGuard(); }, 8000);
    return () => clearInterval(i);
  }, []);

  async function generate() {
    setBusy(true);
    const r = await bfetch("/api/vpn/generate", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ endpoint }) });
    setGenerated(await r.json()); setBusy(false);
  }
  async function connect(config?: string) {
    setBusy(true); setMsg("Connecting…");
    const r = await bfetch("/api/vpn/connect", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(config ? { config } : {}) });
    const d = await r.json();
    setMsg(
      d?.tunnelUp || d?.alreadyUp
        ? "✅ VPN tunnel is up on your PC."
        : `❌ ${d?.hint || d?.error || d?.message || (d?.requiresApproval ? "Approval required." : JSON.stringify(d).slice(0, 200))}`,
    );
    setBusy(false); refresh(); refreshGuard();
  }
  async function disconnect() {
    setBusy(true);
    await bfetch("/api/vpn/disconnect", { method: "POST" });
    setMsg("VPN disconnected."); setBusy(false); refresh();
  }
  function download() {
    const blob = new Blob([generated.config], { type: "text/plain" });
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "whitty-vpn.conf"; a.click();
  }

  const up = status?.tunnelUp;
  const needsProtection = guard?.recommend === true;
  return (
    <div className="rounded-xl border border-violet-500/30 bg-violet-500/5 p-4">
      <div className="flex items-center justify-between">
        <div className="text-sm font-bold">🔐 One-Click VPN (WireGuard)</div>
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${up ? "bg-emerald-500/20 text-emerald-300" : "bg-slate-700 text-slate-300"}`}>
          {up ? "● TUNNEL UP" : "○ OFFLINE"}
        </span>
      </div>
      {diag && diag.current === false && (
        <div className="mt-2 rounded-lg border border-red-500/40 bg-red-500/10 p-2 text-[11px] text-red-100">
          <div className="font-bold">Daemon is an old build{diag.build ? ` (${diag.build})` : ""}</div>
          <div className="mt-0.5 text-red-100/80">{diag.message}</div>
          {diag.restart && (
            <div className="mt-1">
              <code className="block break-all rounded bg-black/40 p-1.5 font-mono text-[10px] text-amber-200">{diag.restart}</code>
              <button onClick={() => navigator.clipboard?.writeText(diag.restart)} className="mt-1 rounded bg-slate-800 px-2 py-1 text-[10px] font-semibold text-slate-200 hover:bg-slate-700">
                Copy command
              </button>
            </div>
          )}
        </div>
      )}
      {!diag && guard?.daemonOutOfDate && (
        <div className="mt-2 rounded-lg border border-amber-500/40 bg-amber-500/10 p-2 text-[11px] text-amber-100">
          ⚠ {guard.reason}
        </div>
      )}
      {needsProtection && (
        <div className="mt-2 rounded-lg border border-amber-500/50 bg-amber-500/10 p-2">
          <div className="text-[11px] font-bold text-amber-200">⚠ Unprotected on an open network</div>
          <div className="mt-0.5 text-[11px] text-amber-100/80">{guard?.reason}</div>
          <button onClick={() => connect()} disabled={busy}
            className="mt-2 rounded-lg bg-amber-500 px-3 py-1.5 text-[11px] font-bold text-slate-900 hover:bg-amber-400 disabled:opacity-50">
            {busy ? "Protecting…" : `Protect me on ${guard?.ssid || "this network"}`}
          </button>
        </div>
      )}
      <p className="mt-1 text-xs text-slate-400">Click connect and the daemon installs WireGuard on your PC and brings the tunnel up. Generate a config to add your phone/laptop too.</p>
      {status?.publicIp && <div className="mt-2 text-xs text-emerald-300">Public IP via tunnel: <b>{status.publicIp}</b></div>}
      {status?.wireguardInstalled === false && <div className="mt-2 text-xs text-amber-300">WireGuard not installed yet — Connect will auto-install it.</div>}
      {status && status.hasClientConf === false && (
        <div className="mt-2 rounded-lg border border-sky-500/40 bg-sky-500/10 p-2 text-[11px] text-sky-100">
          No tunnel config on this PC yet, so Connect has nothing to bring up. Paste an exit-node
          WireGuard config below (your VPS, or a provider profile) and press <b>Use this config</b>.
        </div>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        <button onClick={() => connect()} disabled={busy} className="rounded-lg bg-violet-600 px-4 py-2 text-xs font-bold hover:bg-violet-500 disabled:opacity-50">⚡ Connect VPN on My PC</button>
        <button onClick={disconnect} disabled={busy} className="rounded-lg bg-slate-700 px-4 py-2 text-xs font-bold hover:bg-slate-600 disabled:opacity-50">Disconnect</button>
      </div>
      <div className="mt-4 border-t border-slate-800 pt-3">
        <div className="text-xs font-semibold text-slate-300">Paste an exit-node config (WireGuard)</div>
        <textarea
          value={paste}
          onChange={(e) => setPaste(e.target.value)}
          rows={4}
          spellCheck={false}
          placeholder={"[Interface]\nPrivateKey = ...\nAddress = 10.8.0.2/32\n\n[Peer]\nPublicKey = ...\nEndpoint = 203.0.113.10:51820\nAllowedIPs = 0.0.0.0/0"}
          className="mt-2 w-full rounded-lg border border-slate-700 bg-slate-950 p-2 font-mono text-[10px] text-slate-200 outline-none focus:border-violet-500"
        />
        <button
          onClick={() => connect(paste)}
          disabled={busy || !paste.trim()}
          className="mt-2 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold hover:bg-emerald-500 disabled:opacity-50"
        >
          Use this config
        </button>
      </div>
      <div className="mt-4 border-t border-slate-800 pt-3">
        <div className="text-xs font-semibold text-slate-300">Generate device config</div>
        <div className="mt-2 flex gap-2">
          <input value={endpoint} onChange={(e) => setEndpoint(e.target.value)} placeholder="Server endpoint e.g. 203.0.113.10:51820"
            className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2 py-2 text-xs outline-none focus:border-violet-500" />
          <button onClick={generate} disabled={busy || !endpoint} className="rounded-lg bg-slate-700 px-3 py-2 text-xs font-semibold hover:bg-slate-600 disabled:opacity-50">Generate</button>
        </div>
        {generated?.config && (
          <div className="mt-3 space-y-3">
            <div className="flex items-start gap-3">
              {generated.qr && <img src={generated.qr} alt="WireGuard QR" className="h-28 w-28 rounded-lg border border-slate-700 bg-white p-1" />}
              <div className="flex-1">
                <div className="text-[11px] text-slate-400">Scan with the WireGuard app on your phone, or download the .conf</div>
                <button onClick={download} className="mt-2 rounded-lg bg-violet-600 px-3 py-1.5 text-xs font-semibold hover:bg-violet-500">⬇ Download .conf</button>
                <button onClick={() => connect(generated.config)} disabled={busy} className="ml-2 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold hover:bg-emerald-500 disabled:opacity-50">Apply to My PC</button>
              </div>
            </div>
            <pre className="max-h-40 overflow-auto rounded-lg bg-slate-950 p-2 text-[10px] text-violet-200">{generated.config}</pre>
          </div>
        )}
      </div>
      {msg && <div className="mt-3 text-xs text-slate-300">{msg}</div>}
    </div>
  );
}
