/**
 * Cloudflare Worker: Telegram Forum Topic `/test` -> GitHub Actions workflow_dispatch
 *
 * Usage inside your SSC CGL Prep Radar Telegram group:
 *   /test        -> Default set for the topic you typed in (20 Qs, or 60 Qs in Mocks)
 *   /test 15     -> 15 fresh questions in that exact topic (clamped 5..60)
 *
 * Required Cloudflare Worker Secrets (set via Dashboard or `wrangler secret put`):
 *   TELEGRAM_BOT_TOKEN   - Your bot token from @BotFather
 *   TELEGRAM_CHAT_ID     - "-1005755700591"
 *   WEBHOOK_SECRET       - Any random secret string passed to Telegram setWebhook
 *   GH_PAT               - Fine-grained GitHub PAT (Actions: Read & Write on arunbalajib/ssc-cgl-radar)
 */

const GITHUB_REPO = "arunbalajib/ssc-cgl-radar";
const WORKFLOW_FILE = "ssc_radar.yml";

const THREAD_TO_TOPIC = {
  4:  { key: "quant_maths",        label: "Quant & Advance Maths",  defaultCount: 20 },
  7:  { key: "reasoning_gi",       label: "Reasoning & GI",         defaultCount: 20 },
  9:  { key: "english_ssc",        label: "English (SSC)",          defaultCount: 20 },
  11: { key: "general_awareness",  label: "General Awareness & CA", defaultCount: 20 },
  13: { key: "computer_tier2",     label: "Computer (Tier 2)",      defaultCount: 15 },
  15: { key: "mocks_and_revision", label: "Mocks & Revision",       defaultCount: 60 },
};

async function sendTelegramMessage(token, chatId, threadId, text) {
  const payload = { chat_id: chatId, text, parse_mode: "HTML" };
  if (threadId) payload.message_thread_id = threadId;
  await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export default {
  async fetch(request, env) {
    if (request.method === "GET") {
      return new Response("SSC CGL Prep Radar Telegram Bridge OK", { status: 200 });
    }
    if (request.method !== "POST") {
      return new Response("Method Not Allowed", { status: 405 });
    }

    // 1. Verify Telegram webhook secret header
    const incomingSecret = request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "";
    if (env.WEBHOOK_SECRET && incomingSecret !== env.WEBHOOK_SECRET) {
      return new Response("Unauthorized", { status: 401 });
    }

    let update;
    try {
      update = await request.json();
    } catch {
      return new Response("Bad Request", { status: 400 });
    }

    const msg = update.message;
    if (!msg || !msg.text) {
      return new Response("OK", { status: 200 });
    }

    // 2. Restrict strictly to your private SSC CGL Prep Radar group
    const chatId = String(msg.chat?.id ?? "");
    if (env.TELEGRAM_CHAT_ID && chatId !== String(env.TELEGRAM_CHAT_ID)) {
      return new Response("OK", { status: 200 });
    }

    // 3. Parse `/test` or `/test 20` (also handles `/test@botname 20`)
    const text = msg.text.trim();
    const match = text.match(/^\/test(?:@\w+)?(?:\s+(\d+))?$/i);
    if (!match) {
      return new Response("OK", { status: 200 });
    }

    const threadId = msg.message_thread_id;
    const topic = THREAD_TO_TOPIC[threadId];
    if (!topic) {
      await sendTelegramMessage(
        env.TELEGRAM_BOT_TOKEN,
        chatId,
        threadId,
        "Please send <code>/test</code> or <code>/test 20</code> inside one of the 6 subject topics."
      );
      return new Response("OK", { status: 200 });
    }

    let count = match[1] ? parseInt(match[1], 10) : topic.defaultCount;
    if (Number.isNaN(count)) count = topic.defaultCount;
    count = Math.max(5, Math.min(60, count));

    // 4. Trigger GitHub Actions workflow_dispatch
    const ghRes = await fetch(
      `https://api.github.com/repos/${GITHUB_REPO}/actions/workflows/${WORKFLOW_FILE}/dispatches`,
      {
        method: "POST",
        headers: {
          Authorization: `Bearer ${env.GH_PAT}`,
          Accept: "application/vnd.github+json",
          "User-Agent": "ssc-cgl-radar-worker",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          ref: "main",
          inputs: {
            slot: "on_demand",
            topic: topic.key,
            count: String(count),
            dry_run: "false",
          },
        }),
      }
    );

    if (ghRes.ok) {
      const extra =
        topic.key === "mocks_and_revision"
          ? "\nIt will also refresh your timed CBT mock link."
          : "";
      await sendTelegramMessage(
        env.TELEGRAM_BOT_TOKEN,
        chatId,
        threadId,
        `⏳ Generating <b>${count}</b> fresh <b>${topic.label}</b> questions…\nPolls will start arriving in ~60–90 seconds!${extra}`
      );
    } else {
      const errText = await ghRes.text();
      await sendTelegramMessage(
        env.TELEGRAM_BOT_TOKEN,
        chatId,
        threadId,
        `⚠️ Could not trigger workflow (GitHub HTTP ${ghRes.status}). Check GH_PAT permissions.`
      );
      console.error("GitHub dispatch failed:", ghRes.status, errText);
    }

    return new Response("OK", { status: 200 });
  },
};
