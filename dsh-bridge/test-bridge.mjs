import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import assert from "node:assert/strict";

const home = fs.mkdtempSync(path.join(os.tmpdir(), "pet-bridge-test-"));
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
      return {
        status: "ready",
        value: { name: "测试小蓝鱼", avatarUrl: null, contact: "test" },
      };
    },
    async getBalance() {
      return {
        status: "ready",
        value: [{ currency: "CNY", balance: "12.50" }],
        bonusWallets: [{ currency: "CNY", balance: "1.00" }],
      };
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
await mod.apply(ctx, { model: "deepseek-flash" });
await new Promise((r) => setTimeout(r, 250));
const runtimeFile = path.join(home, "pet-bridge", "runtime.json");
for (let i = 0; i < 30 && !fs.existsSync(runtimeFile); i++) {
  await new Promise((r) => setTimeout(r, 100));
}
const runtime = JSON.parse(fs.readFileSync(runtimeFile, "utf8"));
const base = `http://127.0.0.1:${runtime.port}`;
const stateRes = await fetch(`${base}/state`, {
  headers: { "x-pet-token": runtime.token },
});
assert.equal(stateRes.status, 200);
const state = await stateRes.json();
assert.equal(state.ok, true);
assert.equal(state.account.name, "测试小蓝鱼");
assert.equal(state.account.wallets[0].balance, "12.50");
assert.equal(state.status, "idle");

// 模拟一个运行中的 agent，再检查状态。
const statusHandler = handlers.get("agent/status");
statusHandler({ agent: { session: { id: "s1" } }, status: "running" });
const state2 = await (
  await fetch(`${base}/state`, { headers: { "x-pet-token": runtime.token } })
).json();
assert.equal(state2.status, "working");

// 模拟计划审阅的工具调用。
const sessionHandler = handlers.get("session/event");
sessionHandler({ header: { id: "s1" } }, {
  type: "tool/call",
  data: { callId: "c1", name: "ask_user_question", arguments: '{"questions":[{"intent":{"kind":"plan-review"}}]}' },
});
const state3 = await (
  await fetch(`${base}/state`, { headers: { "x-pet-token": runtime.token } })
).json();
assert.equal(state3.status, "plan");

// 权限瀑布：处理期间 /state 必须能看到 pendingApproval。
const approvalHandler = handlers.get("approval/request");
assert.equal(typeof approvalHandler, "function");
let release;
const pending = approvalHandler(
  { id: "approval-1", toolName: "bash", reason: "需要写入权限" },
  () => new Promise((resolve) => (release = resolve)),
);
const stateApproval = await (
  await fetch(`${base}/state`, { headers: { "x-pet-token": runtime.token } })
).json();
assert.equal(stateApproval.status, "approval");
assert.equal(stateApproval.pendingApproval.length, 1);
release("approved");
assert.equal(await pending, "approved");
const stateAfter = await (
  await fetch(`${base}/state`, { headers: { "x-pet-token": runtime.token } })
).json();
assert.equal(stateAfter.status, "plan");

// 未授权必须拒绝。
const denied = await fetch(`${base}/state`);
assert.equal(denied.status, 401);

console.log("bridge state test ok");
for (const d of disposers) {
  try {
    d();
  } catch {}
}
rmSyncSafe(home);

function rmSyncSafe(dir) {
  try {
    fs.rmSync(dir, { recursive: true, force: true });
  } catch {}
}
