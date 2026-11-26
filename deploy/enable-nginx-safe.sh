#!/usr/bin/env bash
# 安全启用 Nginx 反代：只增加 listen 18880，不改 80/443 / 品质分析 18780。
# 任一步失败则不 reload，并尽量撤回本次新增文件。
#
# 用法：
#   sudo bash deploy/enable-nginx-safe.sh [/opt/pcb-8d]
set -euo pipefail

INSTALL_DIR="${1:-/opt/pcb-8d}"
APP_NAME="pcb-8d"
API_PORT=18801
NGINX_PORT=18880
SRC_CONF="${INSTALL_DIR}/deploy/nginx-pcb-8d.conf"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "请使用 root: sudo bash deploy/enable-nginx-safe.sh"
  exit 1
fi

echo "========================================"
echo " 安全启用 Nginx（仅 :${NGINX_PORT}）"
echo " 不会修改现有 80/443 / 18780 站点"
echo "========================================"

if [[ ! -f "${SRC_CONF}" ]]; then
  echo "[FAIL] 找不到配置: ${SRC_CONF}"
  exit 1
fi

if ! command -v nginx >/dev/null 2>&1; then
  echo "[FAIL] 未安装 nginx。请勿用本脚本强装；确认业务方同意后再安装。"
  exit 1
fi

# 公网 /api/ 注入用：从 .env 生成 Key 片段
if [[ -x "${INSTALL_DIR}/deploy/gen-nginx-api-key-inc.sh" ]]; then
  bash "${INSTALL_DIR}/deploy/gen-nginx-api-key-inc.sh" "${INSTALL_DIR}"
else
  echo "[FAIL] 缺少 gen-nginx-api-key-inc.sh"
  exit 1
fi

if grep -E '^\s*listen\s+(\[::\]:)?(80|443|18780)\b' "${SRC_CONF}" >/dev/null; then
  echo "[FAIL] 配置含 listen 80/443/18780，已中止（保护现有站点）"
  exit 1
fi
echo "[OK] 配置未声明 80/443/18780"

if ! ss -lnt | grep -qE "127\.0\.0\.1:${API_PORT}\b"; then
  echo "[FAIL] 本机未监听 127.0.0.1:${API_PORT}。请先启动 pcb-8d："
  echo "       systemctl start pcb-8d && curl -s http://127.0.0.1:${API_PORT}/health"
  exit 1
fi
echo "[OK] API 已监听 127.0.0.1:${API_PORT}"

if ss -lnt | grep -qE ":${NGINX_PORT}\b"; then
  echo "[FAIL] 端口 ${NGINX_PORT} 已被占用，拒绝启用以免冲突："
  ss -lntup | grep -E ":${NGINX_PORT}\b" || true
  exit 1
fi
echo "[OK] 端口 ${NGINX_PORT} 空闲"

TARGET=""
BACKUP=""
CREATED_LINK=0
LINK=""
mkdir -p /www/wwwlogs 2>/dev/null || true

if [[ -d /www/server/panel/vhost/nginx ]]; then
  TARGET="/www/server/panel/vhost/nginx/${APP_NAME}-18880.conf"
elif [[ -d /etc/nginx/sites-available ]]; then
  TARGET="/etc/nginx/sites-available/${APP_NAME}"
  LINK="/etc/nginx/sites-enabled/${APP_NAME}"
elif [[ -d /etc/nginx/conf.d ]]; then
  TARGET="/etc/nginx/conf.d/${APP_NAME}.conf"
else
  echo "[FAIL] 未找到 nginx 站点目录（sites-available / conf.d / 宝塔 vhost）"
  exit 1
fi

if [[ -e "${TARGET}" ]]; then
  BACKUP="${TARGET}.bak.$(date +%Y%m%d%H%M%S)"
  cp -a "${TARGET}" "${BACKUP}"
  echo "[OK] 已备份旧配置 → ${BACKUP}"
fi
cp "${SRC_CONF}" "${TARGET}"
if [[ -d /www/wwwlogs ]]; then
  sed -i 's|/var/log/nginx/|/www/wwwlogs/|g' "${TARGET}" || true
fi
if [[ -n "${LINK}" && ! -e "${LINK}" ]]; then
  ln -s "${TARGET}" "${LINK}"
  CREATED_LINK=1
fi
echo "[OK] 已写入 ${TARGET}"

rollback() {
  echo "[ROLLBACK] nginx -t 失败，撤回本次变更"
  if [[ -n "${BACKUP}" && -f "${BACKUP}" ]]; then
    mv -f "${BACKUP}" "${TARGET}"
  else
    rm -f "${TARGET}"
  fi
  if [[ "${CREATED_LINK}" -eq 1 && -n "${LINK}" ]]; then
    rm -f "${LINK}"
  fi
}

if ! nginx -t; then
  rollback
  exit 1
fi
echo "[OK] nginx -t 通过"

systemctl reload nginx
echo "[OK] 已 systemctl reload nginx（非 restart）"

sleep 1
if ! ss -lnt | grep -qE ":${NGINX_PORT}\b"; then
  echo "[WARN] reload 后未见 :${NGINX_PORT} 监听，请检查 error.log"
  exit 1
fi
echo "[OK] 已监听 :${NGINX_PORT}"

if ss -lnt | grep -qE ':80\b'; then
  echo "[OK] 原 80 仍在监听（未破坏）"
else
  echo "[WARN] 未检测到 :80 监听，请人工确认原站点是否正常"
fi
if ss -lnt | grep -qE ':443\b'; then
  echo "[OK] 原 443 仍在监听（未破坏）"
fi
if ss -lnt | grep -qE ':18780\b'; then
  echo "[OK] 品质分析 :18780 仍在监听（未破坏）"
fi

echo
echo "验证："
echo "  curl -sS http://127.0.0.1:${API_PORT}/health"
echo "  curl -sS http://127.0.0.1:${NGINX_PORT}/health"
echo "  浏览器公网入口: http://<服务器IP>:${NGINX_PORT}/ui/"
echo "  （/api/ 已由 Nginx 注入 Key，页面可直接用）"
echo
echo "品质系统请设置: QA_8D_API_BASE=http://127.0.0.1:${API_PORT}"
echo "完成。现有 80/443/18780 未改配置文件。"
