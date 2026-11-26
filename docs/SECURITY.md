# 安全说明

## 报告敏感数据

本系统处理 PCB 品质客诉、不良率、责任人姓名等**企业内部敏感信息**。部署前请完成 [`企业级开发规范.md`](企业级开发规范.md) 中的生产检查项。

## 生产部署检查清单

- [ ] `APP_ENV=prod`（启动时强制 `8D_ENV=prod`，禁止测试库）
- [ ] `8D_PROD_ALLOW_BRIDGE=0` 且 `8D_PROD_ERP_DB` 指向正式 erp.db
- [ ] `API_KEY` 已设置（≥16 位随机字符串），且已配置到 Dify / 网关
- [ ] `DEBUG=false`
- [ ] `ENABLE_OPENAPI=false`（关闭 Swagger）
- [ ] `MES_MOCK_MODE=false`
- [ ] `MES_ALLOW_MOCK_FALLBACK=false`
- [ ] MES 使用**只读**数据库账号，非 `sa`
- [ ] `MES_READONLY=true`
- [ ] PostgreSQL 强密码，**不暴露**宿主机端口
- [ ] TLS 在反向代理层启用
- [ ] `.env` 未提交到版本库
- [ ] ngrok 仅用于开发调试，生产走内网

## 漏洞报告

如发现安全问题，请联系项目负责人，**勿在公开 Issue 中披露细节**。

## 密钥轮换

| 密钥 | 建议周期 |
|------|----------|
| API_KEY | 90 天 |
| MES_DB_PASSWORD | 按企业 IT 政策 |
| DIFY_8D_API_KEY | 90 天 |
| POSTGRES_PASSWORD | 180 天 |

轮换步骤：生成新密钥 → 更新 Secret → 滚动重启 API → 更新 Dify 环境变量 → 吊销旧密钥。
