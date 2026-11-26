#!/usr/bin/env bash
# PCB 8D 报告系统 — Linux 生产机一键安装（需 root）
# 用法：
#   sudo bash deploy/install.sh
#   sudo bash deploy/install.sh /opt/pcb-8d
#
# 同机安全默认：不装/不启 Nginx，不占 80/443/18765/18780。
set -euo pipefail

APP_NAME="pcb-8d"
INSTALL_DIR="${1:-/opt/pcb-8d}"
SERVICE_USER="${PCB8D_USER:-pcb8d}"
SRC_DIR="$(cd "$(dirname "$0")/.." && pwd)"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "请使用 root 执行: sudo bash deploy/install.sh"
  exit 1
fi

echo "========================================"
echo " 安装 PCB 8D 报告 → ${INSTALL_DIR}"
echo " 源码: ${SRC_DIR}"
echo " 端口: API 127.0.0.1:18801  可选 Nginx :18880"
echo "========================================"

if [[ "${EIGHT_D_INSTALL_SYSTEM_PKGS:-0}" == "1" ]]; then
  if command -v apt-get >/dev/null 2>&1; then
    apt-get update -y
    apt-get install -y python3 python3-venv python3-pip curl
  elif command -v yum >/dev/null 2>&1; then
    yum install -y python3 python3-pip curl
    python3 -m ensurepip --upgrade || true
  else
    echo "[WARN] 未识别包管理器，请自行安装 python3 / venv"
  fi
else
  echo "[INFO] 跳过 apt/yum（同机安全默认）。缺 Python 时:"
  echo "       EIGHT_D_INSTALL_SYSTEM_PKGS=1 sudo bash deploy/install.sh"
fi

if ! id "${SERVICE_USER}" >/dev/null 2>&1; then
  useradd --system --home "${INSTALL_DIR}" --shell /usr/sbin/nologin "${SERVICE_USER}" || true
fi

mkdir -p "${INSTALL_DIR}"
RSYNC_OPTS=(-a)
if [[ "${EIGHT_D_RSYNC_DELETE:-0}" == "1" ]]; then
  RSYNC_OPTS+=(--delete)
  echo "[WARN] EIGHT_D_RSYNC_DELETE=1：将删除目标多余文件"
fi
rsync "${RSYNC_OPTS[@]}" \
  --exclude '.venv' \
  --exclude '__pycache__' \
  --exclude '.git' \
  --exclude '.env' \
  --exclude 'logs/*' \
  --exclude 'data/*.db' \
  --exclude 'frontend/node_modules' \
  --exclude 'backend/.venv' \
  "${SRC_DIR}/" "${INSTALL_DIR}/"

mkdir -p "${INSTALL_DIR}/data" "${INSTALL_DIR}/logs"

if [[ ! -x "${INSTALL_DIR}/.venv/bin/python" ]]; then
  python3 -m venv "${INSTALL_DIR}/.venv"
fi
"${INSTALL_DIR}/.venv/bin/pip" install -U pip
"${INSTALL_DIR}/.venv/bin/pip" install -r "${INSTALL_DIR}/backend/requirements.txt"

if [[ ! -f "${INSTALL_DIR}/.env" ]]; then
  cp "${INSTALL_DIR}/deploy/env.production.example" "${INSTALL_DIR}/.env"
  # 按安装目录改写默认报告库路径
  sed -i "s|/opt/pcb-8d|${INSTALL_DIR}|g" "${INSTALL_DIR}/.env" || true
  echo "[INFO] 已生成 ${INSTALL_DIR}/.env ，请立即编辑 API_KEY 与库路径"
else
  echo "[INFO] 保留已有 .env"
fi

chown -R "${SERVICE_USER}:${SERVICE_USER}" "${INSTALL_DIR}"
chmod 640 "${INSTALL_DIR}/.env" || true

UNIT="/etc/systemd/system/${APP_NAME}.service"
sed "s|/opt/pcb-8d|${INSTALL_DIR}|g; s|User=pcb8d|User=${SERVICE_USER}|g; s|Group=pcb8d|Group=${SERVICE_USER}|g" \
  "${INSTALL_DIR}/deploy/pcb-8d.service" > "${UNIT}"

systemctl daemon-reload
systemctl enable "${APP_NAME}.service"

echo "[INFO] 已跳过 Nginx（同机安全默认，不碰 80/443/18780）。"
echo "       API 起来且 18880 空闲后，再执行:"
echo "       sudo bash ${INSTALL_DIR}/deploy/enable-nginx-safe.sh ${INSTALL_DIR}"

echo
echo "端口约定（同机勿改占）："
echo "  本系统 API  127.0.0.1:18801   可选 Nginx :18880"
echo "  品质分析    127.0.0.1:18765   Nginx :18780"
echo "  已占用勿碰: 80/443 3306 8080 8787 28080 5432"
echo
echo "下一步："
echo "  1) sudo nano ${INSTALL_DIR}/.env"
echo "  2) sudo -u ${SERVICE_USER} ${INSTALL_DIR}/.venv/bin/python ${INSTALL_DIR}/deploy/preflight_check.py"
echo "  3) sudo systemctl restart ${APP_NAME} && sudo systemctl status ${APP_NAME}"
echo "  4) curl -sS http://127.0.0.1:18801/health"
echo "  5) 品质系统 .env: QA_8D_API_BASE=http://127.0.0.1:18801"
echo "     （若设了 API_KEY，同步 QA_8D_API_KEY）"
