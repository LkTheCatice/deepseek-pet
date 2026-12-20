import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import assert from "node:assert/strict";

const home = fs.mkdtempSync(path.join(os.tmpdir(), "pet-bridge-chat-"));
process.env.DSH_HOME = home;
const handlers = new Map();
const disposers = [];
const scope = {
  on(event, fn) {
    handlers.set(event, fn);
  },
  effect(fn) {
    disposers.push(fn());
  },
};
const ctx = {
  deepseekAccount: {
    async getState() {
      return { status: "credential-stored" };
    },
    async getProfile() {
      return { status: "ready", value: { name: "小蓝鱼", avatarUrl: null, contact: null } };
    },
    async getBalance() {
      return { status: "ready", value: [{ currency: "CNY", balance: "8.88" }], bonusWallets: [] };
    },
    async resolveToken() {
      return "mock-token";
    },
  },
  inject(names, callback) {
    callback(scope);
  },
  on(event, fn) {
    handlers.set(`root:${event}`, fn);
  },
  effect(fn) {
    disposers.push(fn());
  },
};
const mod = await import("./index.js");
await mod.apply(ctx, {});
await new Promise((r) => setTimeout(r, 200));
const runtime = JSON.parse(
  fs.readFileSync(path.join(home, "pet-bridge", "runtime.json"), "utf8")
);

const realFetch = globalThis.fetch;
globalThis.fetch = async (url, init) => {
  if (String(url).includes("api.deepseek.com")) {
    const encoder = new TextEncoder();
    const body = new ReadableStream({
      start(controller) {
        for (const payload of [
          { type: "message_start", message: { usage: { input_tokens: 12 } } },
          { type: "content_block_delta", delta: { type: "thinking_delta", thinking: "先想一下。" } },
          { type: "content_block_delta", delta: { type: "text_delta", text: "你好呀。" } },
          { type: "message_delta", usage: { output_tokens: 4 } },
          { type: "message_stop" },
        ]) {
          controller.enqueue(encoder.encode(`data: ${JSON.stringify(payload)}\n\n`));
        }
        controller.close();
      },
    });
    return new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } });
  }
  return realFetch(url, init);
};

const response = await realFetch(`http://127.0.0.1:${runtime.port}/chat`, {
  method: "POST",
  headers: {
    "content-type": "application/json",
    "x-pet-token": runtime.token,
  },
  body: JSON.stringify({
    messages: [
      { role: "system", content: "test" },
      { role: "user", content: "你好" },
    ],
    model: "deepseek-flash",
  }),
});
assert.equal(response.status, 200);
const text = await response.text();
assert.match(text, /先想一下/);
assert.match(text, /你好呀/);
assert.match(text, /prompt_tokens/);
assert.match(text, /"type":"done"/);
console.log("bridge chat test ok");

globalThis.fetch = realFetch;
for (const d of disposers) {
  try {
    d();
  } catch {}
}
try {
  fs.rmSync(home, { recursive: true, force: true });
} catch {}
