import { NextRequest, NextResponse } from "next/server";
import { bridgeFetch, bridgeUrlFromRequest } from "@/lib/bridge";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const REQUIRED = ["network_state", "network_doctor", "connect_wifi", "open_captive_portal", "vpn_connect", "vpn_status"];

/**
 * One place that answers "is the daemon I am talking to actually the current
 * one?" - because a stale process on the user's PC accepts the TCP connection,
 * answers /health, and then 404s on every new route. Reaching the process is
 * not the same as it being current.
 */
export async function GET(req: NextRequest) {
  const base = bridgeUrlFromRequest(req);
  const health = await bridgeFetch("/health", {}, base).catch((e: any) => ({
    ok: false,
    status: 0,
    data: { error: "bridge_unreachable", detail: String(e?.message || e) },
  }));

  if (!health.ok) {
    return NextResponse.json({
      reachable: false,
      status: health.status,
      base,
      verdict: "cannot_reach_daemon",
      message:
        health.status === 0
          ? "The dashboard cannot reach your PC. If you are on a hotspot with no internet, the tunnel cannot work - use the local console."
          : `The daemon answered HTTP ${health.status} at ${base}.`,
      raw: health.data,
    });
  }

  const data: any = health.data || {};
  const tools: string[] = Array.isArray(data.tools) ? data.tools : [];
  const hasBuild = typeof data.build === "string" && data.build.length > 0;

  // A daemon that predates the local console 404s on "/" - probe it so the UI
  // does not send people to a page that does not exist yet.
  const console = await bridgeFetch("/", {}, base).catch(() => ({ ok: false, status: 0, data: null }));
  const hasConsole = console.ok && console.status === 200;

  const missing = REQUIRED.filter((t) => !tools.includes(t));
  const current = hasBuild && missing.length === 0 && hasConsole;

  return NextResponse.json({
    reachable: true,
    base,
    build: data.build ?? null,
    elevated: data.elevated ?? null,
    toolCount: tools.length,
    tools,
    missing,
    hasConsole,
    current,
    verdict: current
      ? "current"
      : !hasBuild
        ? "stale_no_build"
        : missing.length > 0
          ? "stale_missing_tools"
          : "stale_no_console",
    message: current
      ? `Daemon ${data.build} is up to date (${tools.length} tools).`
      : !hasBuild
        ? "The daemon is an old build: /health has no build field, so every new tool is missing. Restart it."
        : missing.length > 0
          ? `The daemon is an old build - missing ${missing.join(", ")}. Restart it.`
          : "The daemon is current but has no local console route. Pull and restart.",
    restart: missing.length > 0 || !hasBuild || !hasConsole
      ? "cd C:\\Users\\user\\whitty-hybrid; git fetch origin main; git reset --hard origin/main; .\\scripts\\restart-daemon.ps1"
      : null,
  });
}
