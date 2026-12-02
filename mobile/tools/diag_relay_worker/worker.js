/**
 * OASX Mobile 公开版诊断回传中转网关（Cloudflare Workers）。
 *
 * 安全设计：
 * - 公开版 APK / 源码中只写本 Worker 的公开 HTTPS 地址，不包含任何 GitCode Token；
 * - GITCODE_TOKEN 仅保存在 Cloudflare Worker 的加密 Secret 环境变量中；
 * - 仅允许向固定私有仓库的 reports/YYYYMMDD/ 目录追加合法 ZIP（不可覆盖、不可指定仓库）；
 * - 校验客户端标识头、ZIP 魔数、体积上限（2.5 MB）及每 IP/设备限流，防止公开接口被刷爆。
 */

const MAX_ZIP_BYTES = 2.5 * 1024 * 1024;
const MIN_ZIP_BYTES = 64;
const DEFAULT_REPO = 'wrsndm1/oas-diag-private';
const DEFAULT_BRANCH = 'main';
const RATE_WINDOW_MS = 30 * 1000;
const MAX_REQ_PER_WINDOW = 3;

// 同 isolate 内轻量限流兜底（配合 Cloudflare WAF/Rate Limiting 更佳）
const recentHits = new Map();

function jsonResp(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': 'no-store',
    },
  });
}

function safeSlug(raw, fallback, maxLen = 24) {
  const cleaned = String(raw || '')
    .trim()
    .replace(/[^A-Za-z0-9_-]+/g, '_')
    .replace(/^_+|_+$/g, '');
  return (cleaned.slice(0, maxLen) || fallback);
}

function nowBeijingParts() {
  const bj = new Date(Date.now() + 8 * 3600 * 1000);
  const pad = (n, w = 2) => String(n).padStart(w, '0');
  const yyyy = bj.getUTCFullYear();
  const mm = pad(bj.getUTCMonth() + 1);
  const dd = pad(bj.getUTCDate());
  const hh = pad(bj.getUTCHours());
  const mi = pad(bj.getUTCMinutes());
  const ss = pad(bj.getUTCSeconds());
  const ms = pad(bj.getUTCMilliseconds(), 3);
  return {
    day: `${yyyy}${mm}${dd}`,
    ts: `${hh}${mi}${ss}_${ms}`,
    readable: `${yyyy}-${mm}-${dd} ${hh}:${mi}:${ss}`,
  };
}

function decodeBase64ToBytes(b64) {
  const clean = String(b64 || '').replace(/\s+/g, '');
  if (!clean || clean.length > Math.ceil((MAX_ZIP_BYTES * 4) / 3) + 16) {
    throw new Error('诊断包体积超出限制');
  }
  const binary = atob(clean);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return { bytes, cleanB64: clean };
}

function checkRateLimit(key) {
  const now = Date.now();
  const list = (recentHits.get(key) || []).filter((t) => now - t < RATE_WINDOW_MS);
  if (list.length >= MAX_REQ_PER_WINDOW) {
    recentHits.set(key, list);
    return false;
  }
  list.push(now);
  recentHits.set(key, list);
  if (recentHits.size > 500) {
    for (const [k, v] of recentHits.entries()) {
      if (!v.length || now - v[v.length - 1] > RATE_WINDOW_MS) {
        recentHits.delete(k);
      }
    }
  }
  return true;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (request.method === 'GET' && (url.pathname === '/' || url.pathname === '/health')) {
      return jsonResp({
        ok: true,
        service: 'oasx-diag-relay',
        configured: Boolean(env && env.GITCODE_TOKEN),
      });
    }

    if (request.method !== 'POST' || url.pathname !== '/v1/report') {
      return jsonResp({ ok: false, error: 'Not Found' }, 404);
    }

    const clientHeader = request.headers.get('X-OASX-Client') || '';
    if (!clientHeader.startsWith('oasx-mobile-diag/')) {
      return jsonResp({ ok: false, error: '无效的客户端请求头' }, 403);
    }

    if (env.RELAY_APP_KEY) {
      const appKey = request.headers.get('X-OASX-Relay-Key') || '';
      if (appKey !== env.RELAY_APP_KEY) {
        return jsonResp({ ok: false, error: '中转校验失败' }, 403);
      }
    }

    const token = String((env && env.GITCODE_TOKEN) || '').trim();
    const repo = String((env && env.GITCODE_REPO) || DEFAULT_REPO).trim();
    const branch = String((env && env.GITCODE_BRANCH) || DEFAULT_BRANCH).trim() || DEFAULT_BRANCH;
    if (!token || !repo.includes('/')) {
      return jsonResp({ ok: false, error: '中转服务尚未完成服务端凭据配置' }, 503);
    }

    const ip = request.headers.get('CF-Connecting-IP') || 'unknown';
    if (!checkRateLimit(`ip:${ip}`)) {
      return jsonResp({ ok: false, error: '上报过于频繁，请 30 秒后再试' }, 429);
    }

    let body;
    try {
      body = await request.json();
    } catch {
      return jsonResp({ ok: false, error: '请求体不是有效 JSON' }, 400);
    }
    if (!body || typeof body !== 'object') {
      return jsonResp({ ok: false, error: '请求体格式错误' }, 400);
    }

    const clientId = safeSlug(body.client_id, 'anon', 16);
    if (!checkRateLimit(`cid:${clientId}`)) {
      return jsonResp({ ok: false, error: '同设备上报过于频繁，请稍后再试' }, 429);
    }

    let zipBytes;
    let cleanB64;
    try {
      const decoded = decodeBase64ToBytes(body.zip_b64);
      zipBytes = decoded.bytes;
      cleanB64 = decoded.cleanB64;
    } catch (err) {
      return jsonResp({ ok: false, error: err.message || '诊断包解码失败' }, 400);
    }

    if (zipBytes.length < MIN_ZIP_BYTES || zipBytes.length > MAX_ZIP_BYTES) {
      return jsonResp({ ok: false, error: '诊断包大小不在允许范围内' }, 413);
    }

    // 强校验 ZIP 文件头魔数 PK\x03\x04
    if (
      zipBytes[0] !== 0x50 ||
      zipBytes[1] !== 0x4b ||
      zipBytes[2] !== 0x03 ||
      zipBytes[3] !== 0x04
    ) {
      return jsonResp({ ok: false, error: '仅接收合法 ZIP 诊断包' }, 400);
    }

    const trigger = safeSlug(body.trigger, 'manual', 20);
    const task = safeSlug(body.task, 'idle', 28);
    const shortCid = clientId.slice(0, 8);
    const { day, ts, readable } = nowBeijingParts();
    const remotePath = `reports/${day}/${ts}_${trigger}_${task}_${shortCid}.zip`;
    const commitMsg = `diag(${trigger}): ${task} [${shortCid}] ${readable}`;

    const [owner, name] = repo.split('/', 2);
    const encodedPath = remotePath
      .split('/')
      .map((seg) => encodeURIComponent(seg))
      .join('/');
    const upstreamUrl = `https://api.gitcode.com/api/v5/repos/${encodeURIComponent(owner)}/${encodeURIComponent(name)}/contents/${encodedPath}`;

    try {
      const upstreamResp = await fetch(upstreamUrl, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'PRIVATE-TOKEN': token,
          'Content-Type': 'application/json',
          'User-Agent': 'OASX-Diag-Relay/1.0',
        },
        body: JSON.stringify({
          content: cleanB64,
          message: commitMsg,
          branch,
        }),
      });

      if (!upstreamResp.ok) {
        return jsonResp(
          { ok: false, error: `上游存储失败 (HTTP ${upstreamResp.status})` },
          502,
        );
      }

      return jsonResp({
        ok: true,
        path: remotePath,
        size_bytes: zipBytes.length,
        uploaded_at: `${readable} +0800`,
      });
    } catch {
      return jsonResp({ ok: false, error: '连接诊断存储服务超时，请稍后重试' }, 502);
    }
  },
};
