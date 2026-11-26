# 同机安全部署检查清单（8D + 品质分析同一服务器）

## 阶段 0：摸清现有端口（只读）

```bash
ss -lntup | grep -E ':(80|443|3306|5432|5433|8080|8787|18765|18780|18801|18880|28080|8000|8001)\b'
```

| 端口 | 预期归属 | 动作 |
|------|----------|------|
| 80 / 443 | 现有 nginx / MES | **不改配置、不 restart**，最多 reload（且仅新增 18880） |
| 18765 / 18780 | 品质分析 | 勿占用 |
| 8080 / 8787 / 28080 | GraphRAG / zr-gateway / Dify | 勿占用 |
| 18801 / 18880 | **本系统专用** | 部署前须空闲 |

## 阶段 A：只起 API（推荐先做）

```bash
# 确认空闲
ss -lnt | grep 18801 || echo "18801 free"

sudo bash deploy/install.sh /opt/pcb-8d
sudo nano /opt/pcb-8d/.env
# 必填：
#   APP_ENV=prod  8D_ENV=prod
#   8D_API_HOST=127.0.0.1  8D_API_PORT=18801
#   API_KEY=…  8D_PROD_ERP_DB=/www/wwwroot/zr-aicoding/backend/erp.db
#   8D_PROD_ALLOW_BRIDGE=0  LLM_API_KEY=…

sudo -u pcb8d /opt/pcb-8d/.venv/bin/python /opt/pcb-8d/deploy/preflight_check.py
sudo systemctl restart pcb-8d
curl -sS http://127.0.0.1:18801/health
ss -lntup | grep -E ':(80|443|18765|18780|18801)\b'
```

本机验证（SSH 隧道）：

```bash
ssh -L 18801:127.0.0.1:18801 root@<服务器>
# 浏览器 http://127.0.0.1:18801/ui/
```

## 阶段 B：可选 — 增加 :18880（仍不碰 80/443/18780）

```bash
ss -lnt | grep 18880 || echo "18880 free"
sudo bash /opt/pcb-8d/deploy/enable-nginx-safe.sh /opt/pcb-8d
curl -sS http://127.0.0.1:18880/health
ss -lntup | grep -E ':(80|443|18780|18880)\b'   # 80/443/18780 仍应在
```

## 阶段 C：对接品质分析

在品质系统 `/opt/pcb-quality/.env`（或实机路径）：

```env
QA_8D_API_BASE=http://127.0.0.1:18801
QA_8D_API_KEY=<与 pcb-8d 的 API_KEY 一致>
```

```bash
sudo systemctl restart pcb-quality
# 在品质页面试一次 8D 智能生成
```

## 禁止事项

- 不要把 `8D_API_PORT` 设成 80/443/18765/18780/8000/8001/8080/8787
- 不要 `8D_API_HOST=0.0.0.0` 直接对公网（生产必须 127.0.0.1）
- 不要对现有 nginx 做 `restart`；对外入口只用 `enable-nginx-safe.sh` 的 **reload**
- 不要在宿主机再映射 Postgres `5432/5433`（报告库用 sqlite 即可）
