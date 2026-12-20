/**
 * Backfill DSH token usage from durable session logs.
 *
 * Run with Node 22+ (DSH ships a suitable Node):
 *   node dsh-bridge/backfill-usage.mjs
 *
 * Writes %USERPROFILE%\.dsh\pet-bridge\usage-backfill.json (or DSH_HOME).
 * The pet reads this file independently of the live bridge, so no DSH restart
 * is required and a running bridge cannot overwrite the backfill.
 */
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { zstdDecompressSync } from "node:zlib";

const dshHome = process.env.DSH_HOME || path.join(os.homedir(), ".dsh");
const sessionsRoot = path.join(dshHome, "sessions");
const outFile = path.join(dshHome, "pet-bridge", "usage-backfill.json");
const cutoff = Date.now() - 14 * 24 * 60 * 60 * 1000;

function walk(dir, out = []) {
  let entries = [];
  try {
    entries = fs.readdirSync(dir, { withFileTypes: true });
  } catch {
    return out;
  }
  for (const entry of entries) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, out);
    else if (entry.isFile() && entry.name.endsWith(".jsonl.zstd")) out.push(full);
  }
  return out;
}

function usageOf(event) {
  const usage = event?.data?.usage;
  if (!usage || typeof usage !== "object") return null;
  const input = Number(usage.inputTokens ?? 0) || 0;
  const output = Number(usage.outputTokens ?? 0) || 0;
  const cacheRead = Number(usage.cacheReadTokens ?? 0) || 0;
  const cacheWrite = Number(usage.cacheWriteTokens ?? 0) || 0;
  if (!input && !output && !cacheRead && !cacheWrite) return null;
  return {
    prompt_tokens: input + cacheRead + cacheWrite,
    completion_tokens: output,
    total_tokens: Number(usage.totalTokens) || input + output + cacheRead + cacheWrite,
    prompt_cache_hit_tokens: cacheRead,
    prompt_cache_miss_tokens: input + cacheWrite,
  };
}

function dateKey(ms) {
  const d = new Date(ms);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(
    d.getDate()
  ).padStart(2, "0")}`;
}

const events = new Map();
for (const file of walk(sessionsRoot)) {
  let sessionId = path.basename(path.dirname(file));
  let text;
  try {
    text = zstdDecompressSync(fs.readFileSync(file)).toString("utf8");
  } catch {
    continue;
  }
  const turnStarts = new Map();
  for (const line of text.split("\n")) {
    if (!line.trim()) continue;
    let event;
    try {
      event = JSON.parse(line);
    } catch {
      continue;
    }
    if (event.type === "session" && event.id) {
      sessionId = String(event.id);
      continue;
    }
    const turn = Number(event?.data?.turn ?? 0);
    const step = Number(event?.data?.step ?? 0);
    if (event.type === "turn/start") {
      turnStarts.set(turn, Number(event.time) || Date.now());
      continue;
    }
    if (event.type !== "assistant/message") continue;
    const usage = usageOf(event);
    if (!usage) continue;
    const at = Number(event.time) || Date.now();
    if (at < cutoff) continue;
    const start = turnStarts.get(turn) || at;
    const elapsed = Math.max(0, at - start);
    const duration = elapsed >= 250 ? Math.round((elapsed / 1000) * 100) / 100 : 0;
    const id = `${sessionId}:${turn}:${step}`;
    events.set(id, {
      id,
      at,
      date: dateKey(at),
      session: sessionId,
      model:
        event?.data?.message?.source?.model ||
        event?.data?.message?.source?.provider ||
        "deepseek-flash",
      ...usage,
      speed:
        duration > 0
          ? Math.round((usage.completion_tokens / duration) * 10) / 10
          : 0,
      duration,
    });
  }
}

fs.mkdirSync(path.dirname(outFile), { recursive: true });
const rows = [...events.values()].sort((a, b) => a.at - b.at).slice(-2000);
fs.writeFileSync(
  outFile,
  JSON.stringify({ updatedAt: Date.now(), events: rows }, null, 2),
  "utf8"
);
const byDate = {};
for (const row of rows) {
  byDate[row.date] = (byDate[row.date] || 0) + 1;
}
console.log(`backfill: ${rows.length} turns -> ${outFile}`);
console.log(byDate);
