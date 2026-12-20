/**
 * dsh-pet-bridge — 在 DeepSeek Harness 内运行的本地桥接。
 *
 * 它只监听 127.0.0.1，使用随机 token，提供：
 *   GET  /state   账号、工作状态、权限/方案等待状态
 *   POST /chat    DeepSeek 账号专区的 Messages 流，翻译成桌宠可读的 SSE
 *   GET  /health
 *
 * 不把账号 token 写给桌宠；token 只在 Host 进程内存中使用。
 */

import http from "node:http";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import zlib from "node:zlib";
import { randomBytes, randomUUID } from "node:crypto";

export const name = "dsh-pet-bridge";
export const inject = ["deepseekAccount"];

const DEFAULT_MODEL = "deepseek-flash";
const DEFAULT_SYSTEM = "你是一只住在用户桌面上的 DeepSeek 小蓝鱼，名字叫澜澜。回答自然、简洁、聪明，默认不超过 180 个汉字。";
const MAX_BODY = 512 * 1024;

function dshHome() {
  return process.env.DSH_HOME || path.join(os.homedir(), ".dsh");
}

function writeRuntime(file, payload) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = `${file}.${process.pid}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(payload, null, 2), "utf8");
  fs.renameSync(tmp, file);
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    let size = 0;
    const chunks = [];
    req.on("data", (chunk) => {
      size += chunk.length;
      if (size > MAX_BODY) {
        reject(new Error("请求体过大"));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => {
      try {
        const text = Buffer.concat(chunks).toString("utf8");
        resolve(text ? JSON.parse(text) : {});
      } catch (error) {
        reject(new Error("请求 JSON 无法解析"));
      }
    });
    req.on("error", reject);
  });
}

function json(res, status, payload) {
  const body = JSON.stringify(payload);
  res.writeHead(status, {
    "content-type": "application/json; charset=utf-8",
    "cache-control": "no-store",
    "content-length": Buffer.byteLength(body),
  });
  res.end(body);
}

function sse(res, payload) {
  res.write(`data: ${JSON.stringify(payload)}\n\n`);
}

function accountClient() {
  return {
    version: "0.2.1",
    locale: "zh-CN",
    timezoneOffsetSeconds: -new Date().getTimezoneOffset() * 60,
  };
}

function safeNumber(value) {
  const n = Number(value);
  return Number.isFinite(n) ? n : 0;
}

function timestampOf(event) {
  const raw = event?.at ?? event?.timestamp ?? event?.data?.at ?? event?.data?.timestamp;
  if (typeof raw === "number" && Number.isFinite(raw)) {
    return raw < 1e12 ? raw * 1000 : raw;
  }
  if (typeof raw === "string") {
    const parsed = Date.parse(raw);
    if (Number.isFinite(parsed)) return parsed;
  }
  return Date.now();
}

function usageOfEvent(event) {
  const usage = event?.data?.usage || event?.usage || event?.data?.message?.usage;
  if (!usage || typeof usage !== "object") return null;
  const input = safeNumber(
    usage.inputTokens ?? usage.input_tokens ?? usage.prompt_tokens
  );
  const output = safeNumber(
    usage.outputTokens ?? usage.output_tokens ?? usage.completion_tokens
  );
  const cacheRead = safeNumber(
    usage.cacheReadTokens ??
      usage.cache_read_input_tokens ??
      usage.prompt_cache_hit_tokens
  );
  const cacheWrite = safeNumber(
    usage.cacheWriteTokens ?? usage.cache_creation_input_tokens
  );
  const total =
    safeNumber(usage.totalTokens ?? usage.total_tokens) ||
    input + output + cacheRead + cacheWrite;
  if (!input && !output && !cacheRead && !cacheWrite) return null;
  return {
    prompt_tokens: input + cacheRead + cacheWrite,
    completion_tokens: output,
    total_tokens: total,
    prompt_cache_hit_tokens: cacheRead,
    prompt_cache_miss_tokens: input + cacheWrite,
    model: usage.route?.model || null,
  };
}

function dateKey(ms) {
  const d = new Date(ms);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function walkFiles(root, out = []) {
  let entries = [];
  try {
    entries = fs.readdirSync(root, { withFileTypes: true });
  } catch {
    return out;
  }
  for (const entry of entries) {
    const full = path.join(root, entry.name);
    if (entry.isDirectory()) walkFiles(full, out);
    else if (entry.isFile() && entry.name.endsWith(".zstd")) out.push(full);
  }
  return out;
}

function scanUsageHistory() {
  const sessionsRoot = path.join(dshHome(), "sessions");
  const events = new Map();
  for (const file of walkFiles(sessionsRoot)) {
    let text;
    try {
      text = zlib.zstdDecompressSync(fs.readFileSync(file)).toString("utf8");
    } catch {
      continue;
    }
    const session = path.basename(path.dirname(file));
    const attempts = new Map();
    for (const line of text.split("\n")) {
      if (!line.trim()) continue;
      let event;
      try {
        event = JSON.parse(line);
      } catch {
        continue;
      }
      const key = `${event.data?.turn}:${event.data?.step}`;
      if (event.type === "llm/retry-started") {
        attempts.set(key, (attempts.get(key) || 0) + 1);
        continue;
      }
      if (event.type !== "assistant/message" && event.type !== "assistant/attempt") continue;
      const usage = event.data?.usage;
      if (!usage || typeof usage !== "object") continue;
      const input = Number(usage.inputTokens ?? usage.input_tokens ?? 0) || 0;
      const output = Number(usage.outputTokens ?? usage.output_tokens ?? 0) || 0;
      const cacheRead = Number(usage.cacheReadTokens ?? usage.cache_read_input_tokens ?? 0) || 0;
      const cacheWrite = Number(usage.cacheWriteTokens ?? usage.cache_creation_input_tokens ?? 0) || 0;
      if (!input && !output && !cacheRead && !cacheWrite) continue;
      const attempt = attempts.get(key) || 0;
      const id = `${session}:${event.data.turn}:${event.data.step}:${attempt}`;
      const at = Number(event.time) || Date.now();
      events.set(id, {
        id,
        at,
        date: dateKey(at),
        session,
        model: usage.route?.model || modelDefault(),
        prompt_tokens: input + cacheRead + cacheWrite,
        completion_tokens: output,
        total_tokens: input + output + cacheRead + cacheWrite,
        prompt_cache_hit_tokens: cacheRead,
        prompt_cache_miss_tokens: input + cacheWrite,
        uncached_input_tokens: input,
        cache_write_tokens: cacheWrite,
        speed: 0,
        duration: 0,
      });
    }
  }
  const payload = { updatedAt: Date.now(), events: [...events.values()].sort((a, b) => a.at - b.at) };
  const target = path.join(dshHome(), "pet-bridge", "usage-history.json");
  fs.mkdirSync(path.dirname(target), { recursive: true });
  const tmp = `${target}.${process.pid}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(payload, null, 2), "utf8");
  fs.renameSync(tmp, target);
  return payload.events.length;
}

function modelDefault() {
  return DEFAULT_MODEL;
}

function accountStatus() {
  const biliFile = path.join(dshHome(), "bili-duty", "bili_credential.json");
  let signedIn = false;
  try {
    const raw = JSON.parse(fs.readFileSync(biliFile, "utf8"));
    signedIn = Boolean(raw && (raw.sessdata || raw.SESSDATA));
  } catch {
    signedIn = false;
  }
  return {
    updatedAt: Date.now(),
    bilibili: {
      available: true,
      signedIn,
      displayName: null,
      credentialStorage: "bili-duty-plugin",
      capabilities: [
        "video_info",
        "search",
        "subtitle_read",
        "comments_read",
        "danmaku_read",
        "frames_read",
      ],
      writeActions: [],
    },
    qq: {
      available: false,
      signedIn: false,
      displayName: null,
      transport: "onebot",
      capabilities: [],
      writeActions: [],
      reason: "future",
    },
  };
}

export function apply(ctx, config = {}) {
  const port = Number.isInteger(config.port) && config.port > 0 ? config.port : 0;
  const model = typeof config.model === "string" && config.model ? config.model : DEFAULT_MODEL;
  const systemPrompt = typeof config.system === "string" && config.system ? config.system : DEFAULT_SYSTEM;
  const runtimeDir = path.join(dshHome(), "pet-bridge");
  const runtimeFile = path.join(runtimeDir, "runtime.json");
  const token = randomBytes(24).toString("hex");
  const startedAt = Date.now();

  const running = new Map();
  const approvals = new Map();
  const plans = new Map();
  // 陈旧的待决标记最多保留 5 分钟，避免桌宠卡在「疑惑 / 等待确认」。
  const PENDING_TTL_MS = 5 * 60 * 1000;
  // 调试用环形缓冲：把最近收到的 session 事件形状暴露到 /state，方便对账。
  const eventLog = [];
  function noteEvent(type, data) {
    try {
      const callId =
        data?.callId ||
        data?.toolCallId ||
        data?.message?.toolCallId ||
        data?.message?.callId ||
        data?.message?.source?.callId ||
        data?.id ||
        "";
      eventLog.push({
        at: Date.now(),
        type: String(type || ""),
        callId: String(callId).slice(0, 40),
        plans: plans.size,
      });
      if (eventLog.length > 60) eventLog.shift();
    } catch {
      /* 调试代码不许影响主流程 */
    }
  }
  let lastAgent = null;
  let agentRegistry = null;

  let account = null;
  let accountAt = 0;
  let accountPromise = null;
  let server = null;
  let closed = false;
  let usageUpdatedAt = 0;

  // DSH token-meter style per-turn usage, persisted so the pet can catch up
  // after being closed.  This only observes provider-reported usage; it never
  // invents numbers for turns that did not report them.
  const usageFile = path.join(dshHome(), "pet-bridge", "usage.json");
  const usageEvents = new Map();
  const turnStarts = new Map();
  try {
    const raw = JSON.parse(fs.readFileSync(usageFile, "utf8"));
    for (const row of Array.isArray(raw?.events) ? raw.events : []) {
      if (row && typeof row === "object" && row.id) {
        usageEvents.set(String(row.id), row);
      }
    }
    usageUpdatedAt = Number(raw?.updatedAt) || 0;
  } catch {}

  function saveUsage() {
    const cutoff = Date.now() - 14 * 24 * 60 * 60 * 1000;
    const events = [...usageEvents.values()]
      .filter((row) => Number(row.at) >= cutoff)
      .sort((a, b) => Number(a.at) - Number(b.at))
      .slice(-1000);
    usageEvents.clear();
    for (const row of events) usageEvents.set(String(row.id), row);
    usageUpdatedAt = Date.now();
    try {
      writeRuntime(usageFile, { updatedAt: usageUpdatedAt, events });
    } catch {}
  }

  function addUsage(sessionId, event) {
    const usage = usageOfEvent(event);
    if (!usage) return;
    const data = event.data || {};
    const turn = safeNumber(data.turn);
    const step = safeNumber(data.step);
    const id = `${sessionId}:${turn}:${step}`;
    const at = timestampOf(event);
    const start = turnStarts.get(`${sessionId}:${turn}`) || at;
    const elapsedMs = Math.max(0, timestampOf(event) - start);
    // A message can arrive in the same millisecond as turn/start in tests or
    // very short turns; don't publish an absurd tok/s from a zero denominator.
    const duration = elapsedMs >= 250 ? elapsedMs / 1000 : 0;
    const row = {
      id,
      at,
      date: dateKey(at),
      session: sessionId,
      model: usage.model || model,
      prompt_tokens: usage.prompt_tokens,
      completion_tokens: usage.completion_tokens,
      total_tokens: usage.total_tokens,
      prompt_cache_hit_tokens: usage.prompt_cache_hit_tokens,
      prompt_cache_miss_tokens: usage.prompt_cache_miss_tokens,
      speed: duration > 0 ? Math.round((usage.completion_tokens / duration) * 10) / 10 : 0,
      duration: Math.round(duration * 100) / 100,
    };
    usageEvents.set(id, row);
    saveUsage();
  }

  function finishTurn(sessionId, turn) {
    const key = `${sessionId}:${turn}`;
    const start = turnStarts.get(key);
    turnStarts.delete(key);
    if (!start) return;
    const duration = Math.max(0, (Date.now() - start) / 1000);
    let changed = false;
    for (const row of usageEvents.values()) {
      if (row.session === sessionId && row.id.startsWith(`${sessionId}:${turn}:`)) {
        row.duration = duration >= 0.25 ? Math.round(duration * 100) / 100 : 0;
        row.speed =
          row.duration > 0
            ? Math.round((row.completion_tokens / row.duration) * 10) / 10
            : 0;
        changed = true;
      }
    }
    if (changed) saveUsage();
  }

  function usagePayload() {
    const events = [...usageEvents.values()]
      .sort((a, b) => Number(a.at) - Number(b.at))
      .slice(-600);
    const days = {};
    for (const row of usageEvents.values()) {
      const day = days[row.date] || { prompt_tokens: 0, completion_tokens: 0, total_tokens: 0, cache_hit_tokens: 0, requests: 0 };
      day.prompt_tokens += row.prompt_tokens;
      day.completion_tokens += row.completion_tokens;
      day.total_tokens += row.total_tokens;
      day.cache_hit_tokens += row.prompt_cache_hit_tokens;
      day.requests += 1;
      days[row.date] = day;
    }
    return { updatedAt: usageUpdatedAt, events, days };
  }

  function agentKey(agent) {
    return agent?.session?.id || agent?.id || String(agent);
  }

  function refreshState() {
    // 状态只由事件推进，这里保留一个统一入口方便未来扩展。
  }

  async function getAccount(force = false) {
    if (!force && account && Date.now() - accountAt < 15_000) return account;
    if (accountPromise) return accountPromise;
    accountPromise = (async () => {
      try {
        const state = await ctx.deepseekAccount.getState();
        const signedIn = state?.status !== "signed-out";
        if (!signedIn) {
          account = { signedIn: false, name: null, wallets: [], bonusWallets: [] };
          accountAt = Date.now();
          return account;
        }
        const client = accountClient();
        const [profile, balance] = await Promise.all([
          ctx.deepseekAccount.getProfile(client).catch(() => null),
          ctx.deepseekAccount.getBalance(client).catch(() => null),
        ]);
        const p = profile?.status === "ready" ? profile.value : null;
        const wallets = Array.isArray(balance?.value) ? balance.value : [];
        const bonus = Array.isArray(balance?.bonusWallets) ? balance.bonusWallets : [];
        account = {
          signedIn: true,
          name: p?.name || null,
          avatarUrl: p?.avatarUrl || null,
          contact: p?.contact || null,
          wallets,
          bonusWallets: bonus,
          balanceStatus: balance?.status || "unknown",
          fetchedAt: Date.now(),
        };
      } catch (error) {
        account = {
          signedIn: false,
          error: error instanceof Error ? error.message : String(error),
          wallets: [],
          bonusWallets: [],
        };
      } finally {
        accountAt = Date.now();
        accountPromise = null;
      }
      return account;
    })();
    return accountPromise;
  }

  function snapshot() {
    // 兜底：事件偶尔会漏（比如答复走了 UI 分支），陈旧的「待确认 / 待选方案」
    // 会让桌宠永远停在疑惑表情，所以超过 TTL 直接放行。
    const staleBefore = Date.now() - PENDING_TTL_MS;
    for (const [id, row] of plans) {
      if (!row || row.since < staleBefore) plans.delete(id);
    }
    for (const [id, row] of approvals) {
      if (!row || row.since < staleBefore) approvals.delete(id);
    }
    const approvalRows = [...approvals.values()];
    const planRows = [...plans.values()];
    const working = running.size;
    let status = "idle";
    if (approvalRows.length > 0) status = "approval";
    else if (planRows.length > 0) status = "plan";
    else if (working > 0) status = "working";
    return {
      ok: true,
      bridge: "1.0",
      startedAt,
      updatedAt: Date.now(),
      status,
      working,
      pendingApproval: approvalRows,
      pendingPlan: planRows,
      eventLog: eventLog.slice(-30),
      account,
      model,
      usage: usagePayload(),
    };
  }

  async function collectUsage(event) {
    const usage = event?.usage || event?.message?.usage;
    if (!usage || typeof usage !== "object") return null;
    const input = safeNumber(usage.input_tokens ?? usage.prompt_tokens);
    const output = safeNumber(usage.output_tokens ?? usage.completion_tokens);
    const cacheRead = safeNumber(
      usage.cache_read_input_tokens ?? usage.prompt_cache_hit_tokens ?? usage.cache_read ?? 0,
    );
    const cacheWrite = safeNumber(usage.cache_creation_input_tokens ?? 0);
    if (!input && !output) return null;
    return {
      prompt_tokens: input,
      completion_tokens: output,
      total_tokens: input + output,
      prompt_cache_hit_tokens: cacheRead,
      prompt_cache_miss_tokens: Math.max(0, input - cacheRead),
      cache_write_tokens: cacheWrite,
    };
  }

  async function proxyChat(req, res, body) {
    if (!body || !Array.isArray(body.messages)) {
      json(res, 400, { error: "messages 必须是数组" });
      return;
    }
    let tokenValue;
    try {
      tokenValue = await ctx.deepseekAccount.resolveToken("https://api.deepseek.com/anthropic");
    } catch (error) {
      json(res, 401, { error: "DSH 账号未登录或不允许账号认证" });
      return;
    }
    if (!tokenValue) {
      json(res, 401, { error: "DSH 账号未登录" });
      return;
    }

    const system = body.messages
      .filter((m) => m && m.role === "system")
      .map((m) => String(m.content || ""))
      .filter(Boolean)
      .join("\n\n");
    const messages = body.messages
      .filter((m) => m && (m.role === "user" || m.role === "assistant"))
      .map((m) => ({
        role: m.role,
        content: [{ type: "text", text: String(m.content || "") }],
      }));
    if (messages.length === 0) {
      json(res, 400, { error: "没有可发送的消息" });
      return;
    }

    const request = {
      model: typeof body.model === "string" && body.model ? body.model : model,
      max_tokens: Math.max(16, Math.min(4096, Number(body.max_tokens) || 700)),
      stream: true,
      thinking: { type: "enabled" },
      messages,
      ...system ? { system } : {},
    };
    const controller = new AbortController();
    res.on("close", () => {
      if (!res.writableEnded) controller.abort();
    });

    let upstream;
    try {
      upstream = await fetch("https://api.deepseek.com/anthropic/v1/messages", {
        method: "POST",
        signal: controller.signal,
        headers: {
          "content-type": "application/json",
          accept: "text/event-stream",
          "x-dsh-auth-token": tokenValue,
          "anthropic-version": "2023-06-01",
        },
        body: JSON.stringify(request),
      });
    } catch (error) {
      json(res, 502, { error: `无法连接 DeepSeek：${error?.message || error}` });
      return;
    }
    if (!upstream.ok || !upstream.body) {
      let detail = "";
      try {
        const text = await upstream.text();
        detail = text.slice(0, 240);
      } catch {}
      json(res, upstream.status || 502, {
        error: `DeepSeek 返回 HTTP ${upstream.status}${detail ? `：${detail}` : ""}`,
      });
      return;
    }

    res.writeHead(200, {
      "content-type": "text/event-stream; charset=utf-8",
      "cache-control": "no-store",
      connection: "keep-alive",
      "x-accel-buffering": "no",
    });

    const reader = upstream.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let usage = null;
    let finished = false;
    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let split;
        while ((split = buffer.indexOf("\n\n")) >= 0) {
          const block = buffer.slice(0, split);
          buffer = buffer.slice(split + 2);
          const dataLines = block
            .split(/\r?\n/)
            .filter((line) => line.startsWith("data:"))
            .map((line) => line.slice(5).trim());
          if (!dataLines.length) continue;
          const raw = dataLines.join("\n");
          if (raw === "[DONE]") continue;
          let event;
          try {
            event = JSON.parse(raw);
          } catch {
            continue;
          }
          if (event.type === "message_start") {
            usage = await collectUsage(event.message) || usage;
          } else if (event.type === "content_block_delta") {
            const delta = event.delta || {};
            if (delta.type === "thinking_delta" && delta.thinking) {
              sse(res, { type: "reasoning", text: delta.thinking });
            } else if (delta.type === "text_delta" && delta.text) {
              sse(res, { type: "content", text: delta.text });
            }
          } else if (event.type === "message_delta") {
            const deltaUsage = await collectUsage(event);
            if (deltaUsage) {
              usage = {
                ...(usage || {}),
                ...deltaUsage,
                prompt_tokens: usage?.prompt_tokens || deltaUsage.prompt_tokens,
                total_tokens:
                  (usage?.prompt_tokens || deltaUsage.prompt_tokens) +
                  (deltaUsage.completion_tokens || 0),
              };
            }
          } else if (event.type === "error") {
            sse(res, {
              type: "error",
              message: event.error?.message || "DeepSeek 返回错误",
            });
            finished = true;
          } else if (event.type === "message_stop") {
            finished = true;
          }
        }
      }
      if (usage) sse(res, { type: "usage", usage });
      sse(res, { type: "done", finish_reason: finished ? "stop" : "end" });
    } catch (error) {
      if (!controller.signal.aborted) {
        sse(res, {
          type: "error",
          message: `读取 DeepSeek 流失败：${error?.message || error}`,
        });
      }
    } finally {
      if (!res.writableEnded) res.end();
    }
  }

  ctx.inject(["agents"], (scope) => {
    agentRegistry = scope.agents || (typeof scope.get === "function" ? scope.get("agents") : null);
    scope.on("agent/status", ({ agent, status }) => {
      lastAgent = agent || lastAgent;
      const key = agentKey(agent);
      if (status === "running") running.set(key, Date.now());
      else running.delete(key);
      refreshState();
    });
    scope.on("session/event", (_session, event) => {
      if (!event || typeof event !== "object") return;
      noteEvent(event.type, event.data);
      const sessionId = String(
        _session?.id || _session?.header?.id || agentKey(_session)
      );
      if (event.type === "turn/start") {
        turnStarts.set(`${sessionId}:${safeNumber(event.data?.turn)}`, Date.now());
      } else if (
        event.type === "assistant/message" ||
        event.type === "assistant/attempt"
      ) {
        addUsage(sessionId, event);
      } else if (event.type === "turn/end") {
        finishTurn(sessionId, safeNumber(event.data?.turn));
        // 一轮已经收尾，就不该再挂着「等确认 / 等选方案」。
        if (plans.size) plans.clear();
      }
      // DSH 的事件形状（实测 2026-10-30 会话日志）：
      //   tool/call   → { turn, step, callId, name, arguments }
      //   tool/result → { turn, step, message: { role, source:{callId}, toolCallId, content } }
      // 结果事件的 callId 在 message.toolCallId / message.source.callId，
      // 之前只读 data.callId 和 data.id，删的是个错误的键，方案标记永远删不掉。
      const callId =
        event.data?.callId ||
        event.data?.toolCallId ||
        event.data?.message?.toolCallId ||
        event.data?.message?.callId ||
        event.data?.message?.source?.callId ||
        event.data?.id ||
        event.data?.message?.id;
      if (event.type === "approval/asked") {
        const id = String(event.data?.id || event.data?.requestId || `approval-${Date.now()}`);
        approvals.set(id, {
          id,
          tool: event.data?.toolName || "permission",
          reason: event.data?.reason || "",
          since: Date.now(),
        });
      } else if (event.type === "approval/decided") {
        const id = String(event.data?.id || event.data?.requestId || "");
        if (id) approvals.delete(id);
        else {
          const first = approvals.keys().next();
          if (!first.done) approvals.delete(first.value);
        }
      } else if (event.type === "tool/call" || event.type === "tool/call/start") {
        const text = JSON.stringify(event);
        const toolName =
          event.data?.name ||
          event.data?.toolName ||
          event.data?.message?.name ||
          "";
        // DSH's choice question is also a "plan waiting for user" state.
        if (String(toolName) === "ask_user_question" || text.includes("plan-review")) {
          plans.set(String(callId || `plan-${Date.now()}`), {
            callId: callId || null,
            since: Date.now(),
          });
        }
      } else if (event.type === "tool/result") {
        // 有 callId 就精确删；删不掉（或没有 callId）就清最早的一条兜底。
        // 这里不再依赖 callId 一定对得上 —— 之前就是因为对不上而永久残留。
        const before = plans.size;
        if (callId) plans.delete(String(callId));
        if (plans.size === before && plans.size > 0) {
          const first = plans.keys().next();
          if (!first.done) plans.delete(first.value);
        }
      } else if (event.type === "user/message" || event.type === "turn/start") {
        // Choosing a plan/tool question starts the next user turn, but DSH
        // does not always emit a matching tool/result for the old marker.
        // Clear stale plan markers as soon as the user has answered.
        if (plans.size) plans.clear();
      }
      refreshState();
    });
    scope.on("approval/request", async (request, next) => {
      const key = String(request?.callId || request?.id || `approval-${Date.now()}`);
      approvals.set(key, {
        id: key,
        tool: request?.toolName || "permission",
        reason: request?.displayReason || request?.reason || "",
        since: Date.now(),
      });
      try {
        return typeof next === "function" ? await next() : "unavailable";
      } finally {
        approvals.delete(key);
      }
    });
    scope.effect(() => () => {
      running.clear();
      approvals.clear();
      plans.clear();
    }, "pet-bridge.agent-state");
  });

  server = http.createServer(async (req, res) => {
    if (closed) {
      json(res, 503, { error: "bridge closed" });
      return;
    }
    const url = new URL(req.url || "/", `http://${req.headers.host || "127.0.0.1"}`);
    const supplied =
      req.headers["x-pet-token"] ||
      (url.searchParams.get("token") || "");
    if (supplied !== token) {
      json(res, 401, { error: "unauthorized" });
      return;
    }
    try {
      if (req.method === "GET" && url.pathname === "/health") {
        json(res, 200, { ok: true, bridge: snapshot().bridge });
        return;
      }
      if (req.method === "GET" && url.pathname === "/state") {
        await getAccount(url.searchParams.get("force") === "1");
        json(res, 200, snapshot());
        return;
      }
      if (req.method === "GET" && url.pathname === "/accounts/status") {
        json(res, 200, accountStatus());
        return;
      }
      if (req.method === "POST" && url.pathname === "/task") {
        const body = await readBody(req);
        const text = String(body?.text || "").trim();
        if (!text) {
          json(res, 400, { ok: false, error: "空任务" });
          return;
        }
        let agent = lastAgent;
        if (!agent || typeof agent.followup !== "function") {
          const registry = agentRegistry || ctx.agents;
          const all = typeof registry?.list === "function" ? registry.list() : [];
          agent = all.length ? all[all.length - 1] : null;
        }
        if (!agent) {
          json(res, 409, { ok: false, error: "当前没有活动的 DSH 会话" });
          return;
        }
        agent.followup({
          id: randomUUID(),
          role: "user",
          content: [{ type: "text", text }],
          source: { kind: "user" },
        });
        json(res, 200, {
          ok: true,
          queued: true,
          sessionId: String(agent.id || ""),
          pending: Array.isArray(agent.inbox?.nextTurn) ? agent.inbox.nextTurn.length : null,
        });
        return;
      }
      if (req.method === "POST" && url.pathname === "/chat") {
        const body = await readBody(req);
        await proxyChat(req, res, body);
        return;
      }
      json(res, 404, { error: "not found" });
    } catch (error) {
      if (!res.headersSent) {
        json(res, 500, { error: error?.message || String(error) });
      } else if (!res.writableEnded) {
        res.end();
      }
    }
  });

  ctx.effect(() => () => {
    closed = true;
    if (server) {
      try {
        server.close();
      } catch {}
      server = null;
    }
    try {
      const current = JSON.parse(fs.readFileSync(runtimeFile, "utf8"));
      if (current.token === token) fs.unlinkSync(runtimeFile);
    } catch {}
  }, "pet-bridge.http");

  server.on("error", (error) => {
    console.error(`[pet-bridge] HTTP server error: ${error.message}`);
  });
  server.listen(port, "127.0.0.1", () => {
    const address = server.address();
    const actual = typeof address === "object" && address ? address.port : port;
    writeRuntime(runtimeFile, {
      version: 1,
      port: actual,
      token,
      pid: process.pid,
      startedAt,
      model,
    });
    console.log(`[pet-bridge] listening on 127.0.0.1:${actual}`);
  });

  // Durable token history: scan existing DSH session logs so a late-opening
  // pet still sees usage that happened before it started.
  const runUsageScan = () => {
    try {
      scanUsageHistory();
    } catch (error) {
      console.warn("[pet-bridge] usage scan failed", error?.message || error);
    }
  };
  setTimeout(runUsageScan, 300).unref?.();
  setInterval(runUsageScan, 5 * 60 * 1000).unref?.();

  // 先预热一次余额，桌宠第一次打开无需等待。
  queueMicrotask(() => {
    getAccount(true).catch(() => {});
  });
}
