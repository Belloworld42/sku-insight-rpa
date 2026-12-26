#!/bin/zsh
# 将只读结果页 publish_site/index.html 暴露到外网（Cloudflare Quick Tunnel）。
# 依赖本机保持运行；每次重启会生成新的 trycloudflare.com 地址。
set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
SITE="$ROOT/publish_site"
PORT=8766
CLOUDFLARED="/Users/wayne/.npm/_npx/8a26fc3a61fe4212/node_modules/cloudflared/bin/cloudflared"

# Always regenerate the read-only copy from the current index.html so the
# console DOM and its script block stay in sync (otherwise rendering breaks).
python3 -m du_rpa.publish_builder

if ! curl -fsS -o /dev/null "http://127.0.0.1:$PORT/" 2>/dev/null; then
  (cd "$SITE" && python3 -m http.server "$PORT" --bind 127.0.0.1 > "$ROOT/runs/publish_http.log" 2>&1 &)
  sleep 1
fi
cd "$SITE"
"$CLOUDFLARED" tunnel --url "http://127.0.0.1:$PORT" --no-autoupdate 2>&1 | tee "$ROOT/runs/publish_tunnel.log"
