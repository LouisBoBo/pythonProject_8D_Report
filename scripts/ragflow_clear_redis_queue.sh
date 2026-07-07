#!/bin/bash
# RAGFlow 解析卡死（xxx tasks are ahead in the queue）— 清空 Redis 任务队列
#
# 原因：批量触发解析后，Redis 队列积压，UI/API 点取消无法清空队列。
# 必须在 RAGFlow 服务器上执行（需 docker 权限）。
#
# 用法（在 192.168.60.2 或 RAGFlow 宿主机上）：
#   bash scripts/ragflow_clear_redis_queue.sh
#
# 注意：只清任务队列，不删知识库文档数据。

set -euo pipefail

REDIS_CONTAINER="${REDIS_CONTAINER:-ragflow-redis}"
REDIS_PASS="${REDIS_PASS:-infini_rag_flow}"

echo ">>> 查找 Redis 容器..."
if ! docker ps --format '{{.Names}}' | grep -qi redis; then
  echo "未找到 redis 容器，请手动指定: REDIS_CONTAINER=xxx bash $0"
  docker ps | grep -i redis || true
  exit 1
fi

REDIS_CONTAINER=$(docker ps --format '{{.Names}}' | grep -i redis | head -1)
echo "使用容器: $REDIS_CONTAINER"

echo ">>> 清空 RAGFlow 任务队列（select 1）..."

docker exec -i "$REDIS_CONTAINER" redis-cli -a "$REDIS_PASS" --no-auth-warning <<'REDIS'
SELECT 1
XGROUP DESTROY rag_flow_svr_queue rag_flow_svr_task_broker
XGROUP CREATE rag_flow_svr_queue rag_flow_svr_task_broker $ MKSTREAM
REDIS

# 若上面 CREATE 报错，再执行 FLUSHDB（仅清 db1 任务库）
if docker exec -i "$REDIS_CONTAINER" redis-cli -a "$REDIS_PASS" --no-auth-warning -n 1 XLEN rag_flow_svr_queue 2>/dev/null | grep -qE '^[0-9]+$'; then
  LEN=$(docker exec -i "$REDIS_CONTAINER" redis-cli -a "$REDIS_PASS" --no-auth-warning -n 1 XLEN rag_flow_svr_queue 2>/dev/null | tr -d '\r')
  if [ "${LEN:-0}" -gt 100 ]; then
    echo ">>> 队列仍很长($LEN)，执行 FLUSHDB 1 ..."
    docker exec -i "$REDIS_CONTAINER" redis-cli -a "$REDIS_PASS" --no-auth-warning -n 1 FLUSHDB
    docker exec -i "$REDIS_CONTAINER" redis-cli -a "$REDIS_PASS" --no-auth-warning <<'REDIS2'
SELECT 1
XGROUP CREATE rag_flow_svr_queue rag_flow_svr_task_broker $ MKSTREAM
REDIS2
  fi
fi

echo ">>> 完成。建议在 RAGFlow 界面一次只手动解析 1 个文件测试。"
