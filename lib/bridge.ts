// Server-side client for the Local Python Daemon (The Hands).
const DEFAULT_URL = (process.env.BRIDGE_URL || "http://localhost:8765").replace(/\/$/, "");
const BRIDGE_TOKEN = process.env.BRIDGE_TOKEN || "";

// Only these hosts may be used as a bridge target when the browser supplies one
// (lets you point at a fresh Cloudflare Tunnel URL without redeploying).
// Extra hosts you explicitly trust, e.g. BRIDGE_ALLOWED_HOSTS="witty.mydomain.com"
// (needed once you move from a quick tunnel to a named Cloudflare tunnel that
// serves your own hostname). Comma-separated, host[:port], no scheme.
const EXTRA_HOSTS = (process.env.BRIDGE_ALLOWED_HOSTS || "")
  .split(",")
  .map((h) => h.trim().toLowerCase().replace(/^https?:\/\//, "").replace(/\/$/, ""))
  .filter(Boolean);

const ALLOWED_HOSTS = [
  /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/i,
  /^https:\/\/[a-z0-9-]+\.trycloudflare\.com$/i,
  /^https:\/\/[a-z0-9-]+\.ngrok-free\.app$/i,
  /^https:\/\/[a-z0-9-]+\.ngrok\.io$/i,
  /^https:\/\/[a-z0-9-]+\.loca\.lt$/i,
  /^https:\/\/[a-z0-9-]+(\.[a-z0-9-]+)*\.ts\.net$/i,
];

export function resolveBridgeUrl(override?: string | null): string {
  if (!override) return DEFAULT_URL;
  // Be forgiving about what gets pasted in: "tailscale funnel" prints the URL
  // with a trailing slash, people paste it without a scheme, or with whitespace.
  let url = String(override).trim().replace(/\/+$/, "");
  if (!url) return DEFAULT_URL;
  if (!/^https?:\/\//i.test(url)) {
    const bareLocal = /^(localhost|127\.0\.0\.1)(:\d+)?$/i.test(url);
    url = `${bareLocal ? "http" : "https"}://${url}`;
  }
  if (url === DEFAULT_URL) return url;
  if (ALLOWED_HOSTS.some((re) => re.test(url))) return url;
  try {
    const host = new URL(url).host.toLowerCase();
    if (EXTRA_HOSTS.includes(host)) return url;
  } catch {
    return DEFAULT_URL;
  }
  return DEFAULT_URL;
}

/**
 * The daemon answers /execute with an envelope: {ok, tool, result}. Routes that
 * forward it verbatim make the UI read `.ok` from the envelope - which is
 * always true - so a failed connect looked successful. Merge the inner result
 * over the envelope so field lookups work either way.
 */
export function unwrapBridge<T = any>(data: any): T {
  if (data && typeof data === "object" && "result" in data) {
    const inner = (data as any).result;
    if (inner && typeof inner === "object" && !Array.isArray(inner)) {
      return { ...(data as any), ...(inner as any) } as T;
    }
    return inner as T;
  }
  return data as T;
}

export function bridgeUrlFromRequest(req: Request): string {
  const header = req.headers.get("x-bridge-url");
  if (header) return resolveBridgeUrl(header);
  // ?bridge= lets you debug a tunnel from a browser or curl without setting
  // headers. It goes through the same allowlist as the header, so it cannot be
  // used to make the server fetch an arbitrary host.
  try {
    const q = new URL(req.url).searchParams.get("bridge");
    if (q) return resolveBridgeUrl(q);
  } catch {}
  return resolveBridgeUrl(null);
}

export async function bridgeFetch(path: string, init: RequestInit = {}, baseUrl?: string) {
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), 25000);
  const base = (baseUrl || DEFAULT_URL).replace(/\/$/, "");
  try {
    const res = await fetch(`${base}${path}`, {
      ...init,
      signal: ctrl.signal,
      cache: "no-store",
      headers: { "Content-Type": "application/json", ...(BRIDGE_TOKEN ? { Authorization: `Bearer ${BRIDGE_TOKEN}` } : {}), ...(init.headers || {}) },
    });
    const text = await res.text();
    let data: any; try { data = JSON.parse(text); } catch { data = { raw: text.slice(0, 2000) }; }
    return { ok: res.ok, status: res.status, data };
  } catch (e: any) {
    return { ok: false, status: 0, data: { error: "bridge_unreachable", detail: String(e?.message || e), hint: "Is the daemon running on your PC? cd daemon && python main.py — and does the tunnel URL match?" } };
  } finally { clearTimeout(t); }
}

export async function bridgeStatus(baseUrl?: string) {
  return bridgeFetch("/status", {}, baseUrl);
}

// `approved` MUST be a top-level field of the request body — that is what the
// daemon's safety gate reads (body["approved"]). Nesting it inside `args` makes
// every mutating call bounce back with "needs human approval".
export async function bridgeExecute(
  tool: string,
  args: Record<string, any> = {},
  baseUrl?: string,
  approved?: boolean,
) {
  const body: Record<string, any> = { tool, args };
  if (approved !== undefined) body.approved = approved;
  return bridgeFetch("/execute", { method: "POST", body: JSON.stringify(body) }, baseUrl);
}
