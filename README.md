# 拾忆 · Shiyi

把你和某个人的聊天记录、文档、口述素材，重建为一个可以继续对话、可以被你不断纠偏的角色。

> Persona + Relationship Memory + GraphRAG，私密、温柔、可控。

## Stack

- Backend: FastAPI · SQLAlchemy 2.0 async · PostgreSQL 16 · Redis · ArangoDB 3.12 (graph + vector)
- Frontend: Next.js 14 (App Router) · TypeScript · Tailwind · React Query · Zustand · React Flow
- Document parsing: MinerU
- Models: SiliconFlow Chat (GLM-4.7) · Embeddings (Qwen3-Embedding-8B) · Rerank (bge-reranker-v2-m3)
- Auth: Email + 密码 + JWT (HS256, 7d)
- Billing: 本地 credits 计数（无 Stripe）

See `docs/shiyi-platform-plan.md` for full architecture.

## Quick start

```bash
cp backend/.env.example backend/.env   # 填入 SiliconFlow / MinerU / JWT secret
cp infra/.env.example infra/.env       # 设置 DOMAIN / ADMIN_EMAIL / 数据库密码
cd infra
docker compose up --build
```

Caddy 监听 80/443，根据 `infra/.env` 中的 `DOMAIN` 自动签发 TLS 证书。
本地调试可设 `DOMAIN=localhost` 直接走 HTTP。

Services（仅 Caddy 暴露在公网；其他服务只在 docker 内网）：

- 入口 `https://${DOMAIN}` （前端） / `https://${DOMAIN}/api/*` （后端）
- Postgres / Redis / ArangoDB / Backend / Frontend 都在内网，不再映射到宿主机端口

### 创建首个管理员

平台为邀请制（`/api/auth/signup` 默认返回 403），所有账号都由管理员创建。
首次部署后用脚本拉起一个 admin：

```bash
docker compose exec backend python -m scripts.create_admin you@example.com 'StrongPass123!' --name "Admin"
```

之后用该账号登录，进入 `/admin/users` 创建普通用户。

## API surface

`/api/auth/*` · `/api/characters/*` · `/api/characters/{id}/{sources,build,memory,persona,versions,corrections,graph}` · `/api/chat/*` · `/api/jobs/{id}` · `/api/me/billing` · `/api/me/export` · `/api/admin/*`

## Run smoke tests

```bash
cd backend
pip install -e ".[dev]"
pytest -q
```

## Frontend pages

`/login` · `/signup` · `/dashboard` · `/characters/new` · `/characters/[id]/{sources,build,memory,persona,graph,versions,corrections}` · `/chat/[id]` · `/settings/{billing,privacy}`
