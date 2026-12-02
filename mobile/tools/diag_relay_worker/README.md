# OASX 公开版诊断中转网关（Cloudflare Workers）

用于让 **公开版 OASX Mobile** 免配置直接上传脱敏诊断包到开发者的私有仓库（`wrsndm1/oas-diag-private`），同时 **绝不把任何 GitCode Token 写进公开源码或 APK**。

## 1. 安全机制

- 公开版客户端只请求本网关的 `POST /v1/report`，不含任何仓库 Token；
- `GITCODE_TOKEN` 仅以加密 Secret 方式保存在 Cloudflare 服务端；
- 服务端强制校验 ZIP 文件魔数（`PK\x03\x04`）、体积上限（2.5 MB）、客户端头及频率限制；
- 存储路径完全由服务端按北京时间生成到 `reports/YYYYMMDD/...`，无法篡改或覆盖仓库内其他文件。

## 2. 一键部署步骤

```bash
cd tools/diag_relay_worker
npx wrangler login
npx wrangler secret put GITCODE_TOKEN
npx wrangler deploy
```

> **国内直连建议**：Cloudflare 默认域名 `*.workers.dev` 在国内部分运营商网络可能不稳定，强烈建议在 Cloudflare 后台给该 Worker 绑定一个自定义子域名（如 `diag.yourdomain.com`），再将地址填入 `android/app/src/main/python/oas_mobile/diag_uploader.py` 的 `DEFAULT_PUBLIC_RELAY_URLS`。

## 3. 健康检查

```bash
curl https://<your-worker-domain>/health
# 返回: {"ok":true,"service":"oasx-diag-relay","configured":true}
```
