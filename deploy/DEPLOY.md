# PCB 8D 报告系统 — 生产部署指南

目标：与 **品质分析系统同一台服务器** 共存；用端口区分；**绝不占用** 80/443 及同机已有业务口。

## ★ 同机端口铁律

| 用途 | 地址 | 说明 |
|------|------|------|
| **本系统 API** | **127.0.0.1:18801** | 仅本机；品质系统回调此地址 |
| **本系统 Nginx（可选）** | **:18880** | 对外入口；禁止用 80/443 |
| 品质分析 API | 127.0.0.1:18765 | 勿抢 |
| 品质分析 Nginx | :18780 | 勿抢 |
| 禁止占用 | 80, 443, 8000, 8001, 8080, 8787, 28080, 5432, 3306… | 见 [`ports.py`](ports.py) |

部署前检查：

```bash
ss -lntup | grep -E ':(80|443|18765|18780|18801|18880|8080|8787|28080|5432|3306)\b'
```

逐步清单见 **[SAFE_DEPLOY_CHECKLIST.md](SAFE_DEPLOY_CHECKLIST.md)**。

## 推荐路径：systemd（与品质系统一致）

在生产机：

```bash
cd /path/to/pythonProject_8D_report
sudo bash deploy/install.sh /opt/pcb-8d
sudo nano /opt/pcb-8d/.env          # API_KEY、8D_PROD_ERP_DB、LLM_API_KEY
sudo -u pcb8d /opt/pcb-8d/.venv/bin/python /opt/pcb-8d/deploy/preflight_check.py
sudo systemctl restart pcb-8d
sudo systemctl status pcb-8d
curl -sS http://127.0.0.1:18801/health
```

可选对外入口（**仍不碰 80/443/18780**）：

```bash
ss -lnt | grep 18880 || echo "18880 free"
sudo bash /opt/pcb-8d/deploy/enable-nginx-safe.sh /opt/pcb-8d
```

访问：

- 本机/SSH 隧道：`http://127.0.0.1:18801/health` · `/ui/`
- 启用 Nginx 后：`http://<服务器IP>:18880/ui/`

## 品质系统对接（必做）

品质分析 `.env` 改为指向本系统专用口（不要再用文档里的开发口 8001）：

```env
QA_8D_API_BASE=http://127.0.0.1:18801
QA_8D_API_KEY=<与 8D 的 API_KEY 相同>
QA_8D_API_TIMEOUT=180
```

改完后重启品质服务：`sudo systemctl restart pcb-quality`。

## Docker Compose（可选，慎用）

若坚持 Docker，**生产覆盖必须只绑环回专用口**，见根目录 `docker-compose.prod.yml`：

- API：`127.0.0.1:18801:8000`
- Web：`127.0.0.1:18880:80`
- Postgres：**不**映射宿主机端口（避免抢 5432/5433）

```bash
export POSTGRES_PASSWORD='强密码'
export API_KEY='至少16位随机字符串'
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

同机已有 Postgres / 宝塔面板时，**优先用 systemd + sqlite 报告库**，少一个容器端口面。

## 常用运维

```bash
sudo systemctl restart pcb-8d
sudo journalctl -u pcb-8d -f
curl -sS http://127.0.0.1:18801/health | python3 -m json.tool
curl -sS -H "X-API-Key: $API_KEY" \
  -X POST http://127.0.0.1:18801/api/v1/8d/generate \
  -H 'Content-Type: application/json' \
  -d '{"part_no":"PCB-2024-A","problem_desc":"蚀刻线路缺口"}'
```

## 验收清单

- [ ] `/health` → `eight_d_env=prod`，`zr_erp_db` 指向正式库
- [ ] `ss` 可见 `127.0.0.1:18801`；**无**新增 80/443 监听
- [ ] 品质分析 `18765/18780` 仍正常
- [ ] 品质系统能调通 8D 生成
- [ ] `systemctl` 重启后自动拉起
