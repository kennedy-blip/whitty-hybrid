import { NextResponse } from "next/server";
import { generateText } from "ai";
import { resolveModel } from "@/lib/model";

export const runtime = "nodejs";
export const maxDuration = 60;
export const dynamic = "force-dynamic";

/**
 * Turn an approval click into an assistant message.
 *
 * The Approve/Reject card lives outside the agent loop, so the model never sees
 * the outcome on its own. We can't simply append a tool result with useChat:
 * the request would resend the assistant message carrying an unanswered tool
 * call, which OpenAI-compatible APIs reject ("tool_calls must be followed by
 * tool messages"). So this endpoint takes the plain-text history plus the tool
 * outcome, and returns the follow-up prose. The client renders that as a normal
 * assistant message.
 *
 * Only ids/summaries leave this route in the response - never credentials.
 */

const SAMPLE = {
  count: 2,
  networks: [
    { ssid: "HomeNet", password: "correct-horse-battery", auth: "WPA2-Personal", cipher: "CCMP", open: false },
    { ssid: "CafeGuest", password: null, auth: "Open", cipher: null, open: true },
  ],
};

async function run(req: Request) {
  const url = new URL(req.url);
  let tool = url.searchParams.get("tool") || "wifi_saved_passwords";
  let approved = url.searchParams.get("approved") !== "0";
  let payload: any = url.searchParams.get("sample") === "1" ? SAMPLE : null;
  let history: { role: "user" | "assistant"; content: string }[] = [];

  if (req.method === "POST") {
    const body = await req.json().catch(() => ({} as any));
    tool = String(body?.tool || tool);
    approved = body?.approved !== false;
    payload = body?.result ?? payload;
    history = Array.isArray(body?.history) ? body.history : [];
  }

  const resolved = await resolveModel();
  if (!resolved) return NextResponse.json({ error: "no usable model" }, { status: 503 });

  history = history
    .filter((m) => m && typeof m.content === "string" && m.content.trim() && !m.content.startsWith("[[TOOL_RESULT]]"))
    .slice(-12)
    .map((m) => ({ role: m.role === "assistant" ? "assistant" : "user", content: m.content.slice(0, 4000) }));

  const outcome = approved
    ? `The human APPROVED \`${tool}\`. It ran on their PC and returned:\n${JSON.stringify(payload).slice(0, 6000)}`
    : `The human REJECTED \`${tool}\`. It did not run and must not be retried unless they ask again.`;

  try {
    const out = await generateText({
      model: resolved.model,
      system:
        "You are Whitty, a diagnostic agent. The user is looking at the tool output in a card on screen, " +
        "so do not repeat a raw dump. Summarise in plain language: what was found, anything notable " +
        "(open networks, missing passwords, weak security), and 1-3 concrete next steps. " +
        "If a password is present you may name it for the network it belongs to. Keep it short.",
      messages: [...history, { role: "user", content: `${outcome}\n\nWrite the follow-up for the user now.` }],
      maxTokens: 700,
    });
    return NextResponse.json({ ok: true, tool, approved, model: resolved.id, text: out.text });
  } catch (err: any) {
    return NextResponse.json({ ok: false, error: String(err?.message || err) }, { status: 500 });
  }
}

export async function POST(req: Request) {
  return run(req);
}
export async function GET(req: Request) {
  return run(req);
}
