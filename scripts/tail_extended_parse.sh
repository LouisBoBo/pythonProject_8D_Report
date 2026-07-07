#!/usr/bin/env bash
# 实时查看 Extended 解析日志
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$ROOT/docs/batch_results/ragflow_extended_parse_daemon.log"

if [[ ! -f "$LOG" ]]; then
  echo "日志不存在: $LOG"
  echo "请先启动解析守护进程。"
  exit 1
fi

echo "=== 最近 15 行 ==="
tail -n 15 "$LOG"
echo ""
echo "=== 实时跟踪（每 15~30s 一行，Ctrl+C 退出）==="
echo "文件: $LOG"
tail -n 0 -f "$LOG"
