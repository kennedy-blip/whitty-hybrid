import { NextRequest, NextResponse } from "next/server";
import { bridgeExecute, bridgeUrlFromRequest, unwrapBridge } from "@/lib/bridge";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * "Am I on an untrustworthy network with no tunnel?" - the trigger for one-click
 * connect-and-protect. Read-only: it never starts the VPN by itself, it only
 * tells the UI to offer it.
 */
export async function GET(req: NextRequest) {
  const base = bridgeUrlFromRequest(req);
  const [stateRes, vpnRes] = await Promise.all([
    bridgeExecute("network_state", {}, base),
    bridgeExecute("vpn_status", {}, base),
  ]);
  const state = unwrapBridge<any>(stateRes.data);
  const vpn = unwrapBridge<any>(vpnRes.data);

  if (!stateRes.ok && !stateRes.data) {
    return NextResponse.json({ daemonReachable: false, recommend: false, error: "daemon unreachable" });
  }

  // An older daemon answers /execute with "Unknown tool: network_state" instead
  // of data. Say that plainly rather than pretending the network is encrypted.
  const stateError = typeof state?.error === "string" ? state.error : null;
  const vpnError = typeof vpn?.error === "string" ? vpn.error : null;
  const daemonOutOfDate = Boolean((stateError || vpnError)?.toLowerCase().includes("unknown tool"));
  const noData = !stateError && !state?.interface && !state?.ssid && vpn?.tunnelUp === undefined;

  if (daemonOutOfDate || noData) {
    return NextResponse.json({
      daemonReachable: true,
      daemonOutOfDate,
      ssid: null,
      authentication: null,
      openNetwork: false,
      vpnUp: false,
      recommend: false,
      reason: daemonOutOfDate
        ? "The daemon is running an older build without network_state/vpn_status payloads. Restart it: .\\scripts\\restart-daemon.ps1"
        : "The daemon answered but returned no network data. Restart it: .\\scripts\\restart-daemon.ps1",
      rawStateError: stateError,
      rawVpnError: vpnError,
    });
  }

  const auth = state?.interface?.authentication || null;
  const openNetwork = typeof auth === "string" && /^open/i.test(auth.trim());
  const vpnUp = Boolean(vpn?.tunnelUp);
  const ssid = state?.ssid || null;

  return NextResponse.json({
    daemonReachable: true,
    ssid,
    authentication: auth,
    openNetwork,
    vpnUp,
    wireguardInstalled: vpn?.wireguardInstalled ?? null,
    hasClientConf: vpn?.hasClientConf ?? null,
    recommend: openNetwork && !vpnUp,
    reason: !openNetwork
      ? `'${ssid || "this network"}' uses ${auth || "encrypted"} security - a tunnel is optional here.`
      : vpnUp
        ? `You are on the open network '${ssid}' and the WireGuard tunnel is up - traffic is protected.`
        : `You are on the open network '${ssid}' with no tunnel: anyone nearby can read your traffic.`,
  });
}
