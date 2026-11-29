import { NextResponse } from "next/server";
import { generateText } from "ai";
import { buildAgentTools } from "@/lib/agent-tools";
import { resolveModel, providerInfo } from "@/lib/model";
import { bridgeUrlFromRequest, resolveBridgeUrl } from "@/lib/bridge";

export const runtime = "nodejs";
export const maxDuration = 60;
export const dynamic = "force-dynamic";

/**
 * End-to-end proof that the agent actually calls tools.
 *
 *   GET/POST /api/selftest?goal=wifi_passwords
 *
 * Runs ONE real agent turn against the live model with the real tool set, so a
 * "the agent just talks and nothing happens" regression is one URL away.
 * The bridge URL comes from the x-bridge-url header (same trust model as the
 * chat) or ?bridge=<url>, which still has to pass the host allowlist.
 *
 * Only summaries are returned - never passwords or raw scan payloads.
 */

const GOALS: Record<string, { prompt: string; tool: string; gated: boolean; blurb: string }> = {
  wifi_passwords: {
    prompt: "Show my saved Wi-Fi networks and their passwords.",
    tool: "wifi_saved_passwords",
    gated: true,
    blurb: "asks for the gated Wi-Fi password reveal",
  },
  wifi_scan: {
    prompt: "Scan the Wi-Fi networks around me.",
    tool: "scan_wifi",
    gated: false,
    blurb: "asks for a Wi-Fi scan",
  },
  captive_portal: {
    prompt: "This Wi-Fi says I need to sign in or enter a voucher. What is going on?",
    tool: "captive_portal_status",
    gated: false,
    blurb: "asks about a sign-in / voucher network",
  },
  connect: {
    prompt: "Connect me to TRUTH WIFI and tell me what gate it puts me behind.",
    tool: "connect_wifi",
    gated: true,
    blurb: "asks to join an open hotspot",
  },
  dns: {
    prompt: "Use check_dns to look up example.com.",
    tool: "check_dns",
    gated: false,
    blurb: "asks for a cloud DNS lookup",
  },
};

async function run(req: Request) {
  const url = new URL(req.url);
  let goal = url.searchParams.get("goal") || "";
  if (!goal && req.method === "POST") {
    const body = await req.json().catch(() => ({}));
    goal = String((body as any)?.goal || "");
  }
  const spec = GOALS[goal] || GOALS.wifi_passwords;

  const resolved = await resolveModel();
  if (!resolved) {
    return NextResponse.json({ ok: false, error: "no usable model (see /api/ai-status?ping=1)" }, { status: 503 });
  }

  const override = url.searchParams.get("bridge") || null;
  const bridge = override ? resolveBridgeUrl(override) : bridgeUrlFromRequest(req);

  const started = Date.now();
  let out: any;
  try {
    out = await generateText({
      model: resolved.model,
      maxSteps: 3,
      system:
        "You are a diagnostic agent. Call the appropriate tool immediately for any diagnostic request. " +
        "Never announce that you will call a tool - call it in this turn. Gated tools return " +
        "{requiresApproval:true}; explain that an approval card is now on screen.",
      prompt: spec.prompt,
      tools: buildAgentTools(bridge),
    });
  } catch (err: any) {
    return NextResponse.json({ ok: false, error: String(err?.message || err), model: resolved.id }, { status: 500 });
  }

  const steps: any[] = out.steps || [];
  const calls = steps.flatMap((s) => (s.toolCalls || []).map((c: any) => ({ tool: c.toolName, args: c.args })));
  const results = steps.flatMap((s) => (s.toolResults || []).map((r: any) => ({ tool: r.toolName, result: r.result })));

  const called = calls.some((c) => c.tool === spec.tool);
  const match = results.find((r) => r.tool === spec.tool);
  const r: any = match?.result ?? null;

  const unreachable = r?.error === "bridge_unreachable";
  const requiresApproval = r?.requiresApproval === true;

  // summary only - no credentials
  let resultSummary: any = null;
  if (r) {
    if (unreachable) resultSummary = { error: "bridge_unreachable", hint: r.hint };
    else if (requiresApproval) resultSummary = { requiresApproval: true, message: r.message };
    else if (Array.isArray(r)) resultSummary = { arrayLength: r.length };
    else if (Array.isArray(r?.networks)) resultSummary = { networks: r.networks.length };
    else resultSummary = { keys: Object.keys(r).slice(0, 8) };
  }

  const verdict = !called
    ? `FAIL - the model never called ${spec.tool}; it only talked.`
    : unreachable
      ? `PARTIAL - ${spec.tool} was called, but the daemon was unreachable from Vercel (${bridge}). Check the tunnel URL and that the daemon is running.`
      : spec.gated && requiresApproval
        ? `PASS - ${spec.tool} was called, the daemon refused without approval, and the approval card will render.`
        : `PASS - ${spec.tool} was called and returned data.`;

  return NextResponse.json({
    ok: called && !unreachable,
    goal,
    blurb: spec.blurb,
    model: resolved.id,
    provider: providerInfo().provider,
    bridge,
    bridgeReachable: !unreachable,
    ms: Date.now() - started,
    steps: steps.length,
    toolCalls: calls,
    resultSummary,
    finalText: (out.text || "").slice(0, 500),
    verdict,
  });
}

export async function GET(req: Request) {
  return run(req);
}
export async function POST(req: Request) {
  return run(req);
}
