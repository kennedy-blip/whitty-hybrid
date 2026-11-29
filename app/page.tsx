"use client";
import { useCallback, useEffect, useState } from "react";
import ChatPanel from "@/components/ChatPanel";
import ToolPanel from "@/components/ToolPanel";
import VpnPanel from "@/components/VpnPanel";
import AuditPanel from "@/components/AuditPanel";
import BridgeSetup from "@/components/BridgeSetup";
import { bjson, getBridgeUrl } from "@/lib/bridge-client";

export default function Home() {
  const [bridge, setBridge] = useState<any>(null);
  const [tab, setTab] = useState<"tools" | "audit">("tools");
  // localStorage is browser-only: reading it during render makes the server
  // HTML ("" ) disagree with the first client render (the saved tunnel), which
  // is what triggered React #418/#423/#425. Read it after mount instead.
  const [tunnel, setTunnel] = useState("");
  const [diag, setDiag] = useState<any>(null);

  const poll = useCallback(() => {
    bjson("/api/bridge/status").then(setBridge).catch(() => setBridge({ ok: false }));
    bjson("/api/bridge/diagnose").then(setDiag).catch(() => setDiag(null));
  }, []);

  useEffect(() => {
    setTunnel(getBridgeUrl());
    const sync = () => setTunnel(getBridgeUrl());
    poll();
    const i = setInterval(poll, 10000);
    window.addEventListener("whitty:bridge-changed", poll);
    window.addEventListener("whitty:bridge-changed", sync);
    return () => {
      clearInterval(i);
      window.removeEventListener("whitty:bridge-changed", poll);
      window.removeEventListener("whitty:bridge-changed", sync);
    };
  }, [poll]);

  const online = bridge?.ok;
  const daemonBuild: string | undefined = bridge?.data?.build;
  const daemonTools: string[] = Array.isArray(bridge?.data?.tools) ? bridge.data.tools : [];
  const EXPECTED = ["connect_wifi", "network_state", "open_captive_portal", "wifi_saved_passwords"];
  const missingTools = online ? EXPECTED.filter((t) => !daemonTools.includes(t)) : [];
  const staleDaemon = online && missingTools.length > 0;
  return (
    <div className="flex h-screen flex-col">
      <header className="flex items-center justify-between border-b border-slate-800 px-5 py-3">
        <div>
          <h1 className="text-lg font-black tracking-tight">⚡ Whitty <span className="text-sky-400">Hybrid</span></h1>
          <p className="text-[11px] text-slate-500">AI Diagnostic Agent — Cloud Brain × Local Hands</p>
        </div>
        <div className="flex items-center gap-3">
          <a
            href="http://127.0.0.1:8765"
            target="_blank"
            rel="noreferrer"
            title={
              diag && diag.reachable && diag.hasConsole === false
                ? "Your daemon is an old build - restart it to get the local console"
                : "Works even when this PC has no internet"
            }
            className={`rounded-full border px-3 py-1 text-[11px] ${
              diag && diag.reachable && diag.hasConsole === false
                ? "border-slate-800 text-slate-600"
                : "border-slate-700 text-slate-300 hover:border-sky-500 hover:text-sky-300"
            }`}
          >
            ⌂ Local console{diag && diag.reachable && diag.hasConsole === false ? " (restart)" : ""}
          </a>
          <span className={`rounded-full px-3 py-1 text-[11px] font-semibold ${online ? "bg-emerald-500/20 text-emerald-300" : "bg-red-500/20 text-red-300"}`}>
            {online ? "● Daemon Online" : "○ Daemon Offline"}
          </span>
          {!online && <span className="text-[11px] text-slate-500">{tunnel ? "Tunnel set — start the daemon" : "Start it: python daemon/main.py"}</span>}
          {staleDaemon && (
            <span className="rounded-full bg-amber-500/20 px-3 py-1 text-[11px] font-semibold text-amber-200" title={`missing: ${missingTools.join(", ")}`}>
              ⚠ daemon out of date — restart it
            </span>
          )}
          {online && daemonBuild && (
            <span className="text-[10px] text-slate-600">{daemonBuild}</span>
          )}
        </div>
      </header>
      <div className="grid flex-1 grid-cols-1 lg:grid-cols-[420px_1fr] overflow-hidden">
        <aside className="overflow-y-auto border-r border-slate-800 p-4 space-y-4">
          <BridgeSetup onStatus={setBridge} />
          <VpnPanel />
          <div className="flex gap-2">
            <button onClick={() => setTab("tools")} className={`rounded-lg px-3 py-1.5 text-xs font-bold ${tab === "tools" ? "bg-sky-600" : "bg-slate-800"}`}>Tools</button>
            <button onClick={() => setTab("audit")} className={`rounded-lg px-3 py-1.5 text-xs font-bold ${tab === "audit" ? "bg-sky-600" : "bg-slate-800"}`}>Audit Trail</button>
          </div>
          {tab === "tools" ? <ToolPanel /> : <AuditPanel />}
        </aside>
        <main className="overflow-hidden"><ChatPanel /></main>
      </div>
    </div>
  );
}
