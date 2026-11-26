#!/usr/bin/env bash
# 从 /opt/pcb-8d/.env 生成 Nginx 变量片段（含 API_KEY），供公网 /api/ 注入鉴权头。
# 用法：sudo bash deploy/gen-nginx-api-key-inc.sh [/opt/pcb-8d]
set -euo pipefail

INSTALL_DIR="${1:-/opt/pcb-8d}"
ENV_FILE="${INSTALL_DIR}/.env"
# 宝塔 / 通用兜底路径
OUT1="/www/server/panel/vhost/nginx/pcb-8d-api-key.inc"
OUT2="/etc/nginx/pcb-8d-api-key.inc"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "请使用 root: sudo bash deploy/gen-nginx-api-key-inc.sh"
  exit 1
fi

if [[ ! -f "${ENV_FILE}" ]]; then
  echo "[FAIL] 找不到 ${ENV_FILE}"
  exit 1
fi

API_KEY="$(grep -E '^API_KEY=' "${ENV_FILE}" | tail -1 | cut -d= -f2- | tr -d '\r' | sed 's/^["'\'']//;s/["'\'']$//')"
if [[ ${#API_KEY} -lt 16 ]]; then
  echo "[FAIL] API_KEY 过短或未配置（需 ≥16）"
  exit 1
fi

# 转义 Nginx 双引号
SAFE_KEY="${API_KEY//\\/\\\\}"
SAFE_KEY="${SAFE_KEY//\"/\\\"}"

CONTENT="# 自动生成 $(date '+%F %T') — 勿提交 Git、勿手工长期拷贝
# 来源: ${ENV_FILE}
set \$pcb8d_api_key \"${SAFE_KEY}\";
"

write_out() {
  local dest="$1"
  local dir
  dir="$(dirname "$dest")"
  [[ -d "$dir" ]] || return 1
  printf '%s\n' "${CONTENT}" > "${dest}"
  chmod 600 "${dest}"
  echo "[OK] 已写入 ${dest}"
}

ok=0
if write_out "${OUT1}"; then ok=1; fi
if [[ ! -d /www/server/panel/vhost/nginx ]]; then
  write_out "${OUT2}" && ok=1 || true
fi
if [[ "${ok}" -ne 1 ]]; then
  # 最后尝试 conf.d
  write_out "/etc/nginx/conf.d/pcb-8d-api-key.inc" || {
    echo "[FAIL] 无法写入 api-key include"
    exit 1
  }
fi
