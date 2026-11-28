/**
 * /api/feedback —— 公网「错误反馈」的收件口（外加一个带密钥的取件口）。
 *
 * 为什么要有它：读者是在公网站点上读的，而站点是纯静态的（Cloudflare Pages 只发文件、
 * 没有后端）。Pages Functions 正好补上这一块 —— 读者选一段文字、写「错误原因」、点发送，
 * 前端 POST 到这里，记录进 KV；本机再跑 tools/fetch_feedback.py 把记录拉回来给 AI 改稿。
 *
 * 环境（在 Cloudflare Pages 项目里配，由 tools/setup_feedback_cloud.py 自动写入）：
 *   · KV 命名空间绑定 FEEDBACK      —— 存反馈正文与限流计数
 *   · 变量（文本）     FEEDBACK_KEY —— 取件密钥；没有它 GET 一律 401
 *
 * 没配 KV 时这个文件也不会白屏：GET 不带 key 照样返回 401 那段 JSON，所以它同时可以
 * 当**存活探针**用（刚发布完访问一次 /api/feedback，看到 need key 就说明函数部署成功）。
 *
 * 路由：functions/api/feedback.js → /api/feedback。
 * 刻意不 import 任何东西（用不到 nodejs_compat，函数冷启动也更快）。
 */

// 正常反馈撑死几 KB；超过 32 KB 必然是脚本在灌数据，挡在解析之前，别浪费 CPU
const MAX_BODY = 32768;
// 短字段（页面路径 / 标题）与长字段（原文 / 原因 / 建议）的上限
const MAX_SHORT = 300;
const MAX_LONG = 2000;
// 问题类型白名单（2026-10-08 加，与 shell.js 弹窗 / preview_server / fetch_feedback 一致）
// 每个 IP 每小时最多 100 条：站长本人会集中反馈（第三十二轮曾 24 条连发触发旧限 30），
// 被刷了也不至于把 KV 写爆
const RATE_MAX = 100;
const RATE_TTL = 3600;
// 取件时最多翻 10 页键（1000 个/页）：够用，又不至于让请求迟迟不返回
const LIST_PAGES = 10;
const ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789";

// ---------------------------------------------------------------- 响应

function json(obj, status = 200) {
  const headers = {
    "content-type": "application/json; charset=utf-8",
    // 取件 URL 里带着密钥，绝不能被中间缓存或浏览器留下副本
    "cache-control": "no-store",
  };
  if (obj && obj.retry_after) headers["retry-after"] = String(obj.retry_after);
  return new Response(JSON.stringify(obj), { status, headers });
}

function plainText(s, status = 200) {
  return new Response(s, {
    status,
    headers: {
      "content-type": "text/plain; charset=utf-8",
      "cache-control": "no-store",
    },
  });
}

// 前端可能漏字段、也可能把数字发上来 —— 这里统一成字符串再截断，任何一种都不该让函数炸
function clip(v, max) {
  return String(v === undefined || v === null ? "" : v).slice(0, max);
}

// 一句话版：Markdown 输出里每个字段占一行，正文里的换行会把格式搅乱
function oneLine(v) {
  const s = String(v === undefined || v === null ? "" : v).replace(/\s+/g, " ").trim();
  return s || "（未填）";
}

// ---------------------------------------------------------------- 时间与随机串

// 反馈要按「人看的时间」记，而 Worker 一律跑在 UTC：这里先加 8 小时再按 UTC 读数，
// 免得去碰 Date 的本地时区（在 Cloudflare 上永远是 UTC，碰了反而容易想当然搞错）。
const BJ_MS = 8 * 3600 * 1000;
const pad2 = (n) => String(n).padStart(2, "0");

function bjNow() {
  const d = new Date(Date.now() + BJ_MS);
  const y = d.getUTCFullYear();
  const mo = pad2(d.getUTCMonth() + 1);
  const da = pad2(d.getUTCDate());
  const h = pad2(d.getUTCHours());
  const mi = pad2(d.getUTCMinutes());
  const s = pad2(d.getUTCSeconds());
  return {
    stamp: `${y}${mo}${da}-${h}${mi}${s}`, // KV 键里的 YYYYMMDD-HHMMSS
    hour: `${y}${mo}${da}${h}`,            // 限流窗口 YYYYMMDDHH
    iso: `${y}-${mo}-${da}T${h}:${mi}:${s}+08:00`,
  };
}

// 键里的 4 位随机后缀：同一秒里连点两次也不会互相覆盖。
// 用 crypto 而不是 Math.random —— 后者在并发下更容易撞（虽然 36^4 本来就够大）。
function rand4() {
  const buf = new Uint8Array(4);
  const c = globalThis.crypto;
  if (c && typeof c.getRandomValues === "function") {
    c.getRandomValues(buf);
  } else {
    for (let i = 0; i < 4; i++) buf[i] = Math.floor(Math.random() * 256);
  }
  let s = "";
  for (let i = 0; i < 4; i++) s += ALPHABET[buf[i] % ALPHABET.length];
  return s;
}

// ---------------------------------------------------------------- 限流

// 计数与判断合在一起：先读后写，中间没有 await 间隙上的花样，
// 极端并发下最多多放过去一两条，对「防刷」这个目的完全够。
async function allowRequest(env, ip, hour) {
  const k = `rl:${ip}:${hour}`;
  const cur = parseInt((await env.FEEDBACK.get(k)) || "0", 10) || 0;
  if (cur >= RATE_MAX) return false;
  await env.FEEDBACK.put(k, String(cur + 1), { expirationTtl: RATE_TTL });
  return true;
}

// 下一个整点（北京时间）的秒数，给前端提示「几点能再发」
function secondsUntilNextHour(hour) {
  // hour 形如 2026101215；换成下一小时的整点时间戳
  const y = +hour.slice(0, 4), m = +hour.slice(4, 6), d = +hour.slice(6, 8), h = +hour.slice(8, 10);
  const next = Date.UTC(y, m - 1, d, h + 1) / 1000;
  return Math.max(1, Math.ceil(next - Date.now() / 1000));
}

// ---------------------------------------------------------------- POST：收件

async function handlePost(context) {
  const { request, env } = context;

  if (!env || !env.FEEDBACK) {
    return json({ ok: false, error: "no kv", msg: "云端反馈存储还没配好（缺少 KV 绑定 FEEDBACK）" }, 503);
  }

  // 有 Content-Length 就先挡（不用把几十 MB 读进内存）；没有就按实际字节数再挡一次
  if (Number(request.headers.get("content-length") || 0) > MAX_BODY) {
    return json({ ok: false, error: "too large" }, 413);
  }
  const raw = await request.text();
  if (new TextEncoder().encode(raw).length > MAX_BODY) {
    return json({ ok: false, error: "too large" }, 413);
  }

  let body;
  try {
    body = JSON.parse(raw);
  } catch (e) {
    return json({ ok: false, error: "bad json" }, 400);
  }
  if (!body || typeof body !== "object" || Array.isArray(body)) {
    return json({ ok: false, error: "bad json" }, 400);
  }

  // 先要原因：前端校验万一漏了，也不该往库里塞一条没法处理的空记录
  const reason = clip(body.reason, MAX_LONG).trim();
  if (!reason) {
    return json({ ok: false, error: "need reason", msg: "请填写错误原因" }, 400);
  }

  const rec = {
    id: "",
    ts: "",
    page: clip(body.page, MAX_SHORT).trim(),
    page_title: clip(body.page_title, MAX_SHORT).trim(),
    quote: clip(body.quote, MAX_LONG).trim(),
    reason: reason,
    suggest: clip(body.suggest, MAX_LONG).trim(),
    ua: clip(request.headers.get("user-agent"), MAX_SHORT),
    ip_country: (request.cf && request.cf.country) || "",
    handled: false,
  };

  // 蜜罐：正常读者根本看不见这个字段，只有照着表单结构硬填的机器人会给它赋值。
  // 这里故意回 200 + ok —— 让机器人以为投递成功，免得它换个字段再来试；
  // 也因此绝不能给它任何「被识破」的提示（不落库、不计限流）。
  if (clip(body.hp, MAX_SHORT).trim() !== "") {
    return json({ ok: true, id: "ignored" });
  }

  const ip = request.headers.get("CF-Connecting-IP") || "unknown";
  const t = bjNow();
  if (!(await allowRequest(env, ip, t.hour))) {
    const wait = secondsUntilNextHour(t.hour);
    const min = Math.ceil(wait / 60);
    return json({ ok: false, error: "rate limited", retry_after: wait,
      msg: `提交太频繁，约 ${min} 分钟后可再试` }, 429);
  }

  rec.ts = t.iso;
  rec.id = `${t.stamp}-${rand4()}`;
  await env.FEEDBACK.put(`fb:${rec.id}`, JSON.stringify(rec));
  return json({ ok: true, id: rec.id });
}

// ---------------------------------------------------------------- GET：取件

async function listKeys(env) {
  const keys = [];
  let cursor;
  for (let i = 0; i < LIST_PAGES; i++) {
    const page = await env.FEEDBACK.list({ prefix: "fb:", cursor, limit: 1000 });
    for (const k of page.keys) keys.push(k);
    if (page.list_complete || !page.cursor) break;
    cursor = page.cursor;
  }
  return keys;
}

function clampLimit(v) {
  const n = parseInt(v || "", 10);
  if (!Number.isFinite(n) || n <= 0) return 200;
  return Math.min(n, 500);
}

// 键名是 fb:YYYYMMDD-HHMMSS-xxxx，字典序正好等于时间序：倒排就是「新的在前」。
// 默认按这个顺序取，读者刚提交的那条一定在最上面。
function newestFirst(a, b) {
  if (a.name === b.name) return 0;
  return a.name < b.name ? 1 : -1;
}

function toMarkdown(items) {
  if (!items.length) return "（暂无新反馈）\n";
  const blocks = items.map((r) =>
    [
      `## ${oneLine(r.page_title || r.page)} — ${oneLine(r.id)}`,
      `- 时间：${oneLine(r.ts)}`,
      `- 页面：${oneLine(r.page)}`,
      `- 原文：${oneLine(r.quote)}`,
      `- 错误原因：${oneLine(r.reason)}`,
      `- 修改建议：${oneLine(r.suggest)}`,
    ].join("\n")
  );
  return blocks.join("\n\n") + "\n";
}

async function handleGet(context) {
  const { request, env } = context;
  const url = new URL(request.url);

  // ⚠️ 这段 401 同时是**存活探针**：刚发布完访问一次 /api/feedback（不带 key），
  //    能拿到这段 JSON 就说明函数已经部署上去了。所以它必须排在碰 KV 之前 ——
  //    没配 KV、没配 FEEDBACK_KEY 都不影响它返回。
  const key = url.searchParams.get("key") || "";
  if (!key || !env || key !== (env.FEEDBACK_KEY || null)) {
    return json({ ok: false, error: "need key", service: "feedback" }, 401);
  }

  if (!env.FEEDBACK) {
    return json({ ok: false, error: "no kv", msg: "云端反馈存储还没配好（缺少 KV 绑定 FEEDBACK）" }, 503);
  }

  // 归档完由本机调用：?done=<id> —— 只把这单条的 handled 翻成 true
  const done = (url.searchParams.get("done") || "").trim();
  if (done) {
    const rec = await env.FEEDBACK.get(`fb:${done}`, "json");
    if (!rec || typeof rec !== "object") {
      return json({ ok: false, error: "not found", msg: "没找到这条反馈（可能已经被清掉了）" }, 404);
    }
    rec.handled = true;
    await env.FEEDBACK.put(`fb:${done}`, JSON.stringify(rec));
    return json({ ok: true, done: done });
  }

  const state = (url.searchParams.get("state") || "new").toLowerCase() === "all" ? "all" : "new";
  const format = (url.searchParams.get("format") || "json").toLowerCase();
  const limit = clampLimit(url.searchParams.get("limit"));

  const keys = await listKeys(env);
  keys.sort(newestFirst);

  // 边取边截：state=new 时不能先切片再过滤（被处理过的会占掉名额），
  // 所以按新到旧的顺序一条条看，凑够 limit 就停 —— 不必把整个收件箱读一遍。
  const items = [];
  for (const k of keys) {
    if (items.length >= limit) break;
    const rec = await env.FEEDBACK.get(k.name, "json");
    if (!rec || typeof rec !== "object") continue;
    if (state === "new" && rec.handled === true) continue;
      if (!rec.id) rec.id = k.name.slice(3); // 老记录万一没写 id，用键名兜底
    items.push(rec);
  }

  if (format === "md") return plainText(toMarkdown(items));
  return json({ ok: true, count: items.length, items: items });
}

// ---------------------------------------------------------------- 入口

export async function onRequestPost(context) {
  try {
    return await handlePost(context);
  } catch (e) {
    // 兜底：函数里任何没接住的异常都会变成 Cloudflare 的 500 白页，
    // 前端拿到 HTML 只会显示「发送失败」，排查时一点线索都没有。
    // 这里始终回 JSON，并把这句短原因捎上（不含密钥、不含正文）。
    const why = String((e && e.message) || e || "unknown").slice(0, 120);
    return json({ ok: false, error: "server error", msg: `服务器内部错误（${why}），请稍后重试` }, 500);
  }
}

export async function onRequestGet(context) {
  try {
    return await handleGet(context);
  } catch (e) {
    const why = String((e && e.message) || e || "unknown").slice(0, 120);
    return json({ ok: false, error: "server error", msg: `服务器内部错误（${why}），请稍后重试` }, 500);
  }
}

// 其它方法（PUT / DELETE …）走这里：照样给 JSON，前端好统一处理
export async function onRequest() {
  return json({ ok: false, error: "method not allowed", msg: "只支持 GET 与 POST" }, 405);
}
