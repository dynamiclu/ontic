# Ontic · 部署脚本（单端口一体化）

> 参考 bayeragent：FastAPI 直接托管 **前端静态产物 + API**，一个进程一个端口，PM2 守护，无需 nginx。
> 依赖服务（Neo4j / PostgreSQL / Redis）走项目自带的 `docker-compose.yml`，只绑定本机。

## 环境分工

| 环境 | 图后端 | 镜像库 | 向量 | 说明 |
|------|--------|--------|------|------|
| 线上 | **Neo4j** | SQLite（待切 PG） | none（待接 pgvector） | 见文末 TODO |
| 本地 | memory | SQLite | none | 零配置，无需任何容器 |

## 文件

```
scripts/
├── deploy.sh     # 一键部署（装 Docker + 依赖服务 + 构建前端 + PM2 启动）
└── uninstall.sh  # 卸载（停应用 + 停依赖服务 + 清理临时文件）
```

## 快速开始

```bash
# 1. 上传代码到 ECS
scp -r ontic/ root@your-server:/root/

# 2. SSH 进去，一键部署
ssh root@your-server
cd /root/ontic
sudo bash scripts/deploy.sh
```

脚本会自动：装 Python 3.12+（Ubuntu 22.04 走 deadsnakes）→ 装 Docker（阿里云源，仅依赖服务用）→ `docker compose up -d` 启动 Neo4j/PG/Redis → 装 PM2 → 建 `backend/.venv` 装后端（含 `[neo4j]` 驱动）→ 构建前端到 `frontend/build/` → 生成 `backend/.env`（随机 JWT secret + 随机管理员密码，图后端指向 Neo4j）→ `pm2 start` + `save` → 健康检查 `/healthz`。

## 环境变量

| 变量 | 默认 | 说明 |
|------|------|------|
| `APP_PORT` | `8000` | 对外唯一端口（前端 + API） |
| `ADMIN_EMAIL` | `admin@ontic.local` | bootstrap 管理员邮箱 |
| `ADMIN_PASSWORD` | 随机生成 | bootstrap 管理员密码 |
| `LLM_API_KEY` | — | 阿里云百炼 DashScope key |
| `LOG_DIR` | `/var/log/ontic` | PM2 日志目录 |

```bash
sudo APP_PORT=9000 LLM_API_KEY=sk-xxx bash scripts/deploy.sh
```

## 架构

```
Browser ──HTTP──▶ uvicorn :8000 ──▶ /api/*        → FastAPI（API）
                                    /_app/*       → StaticFiles（SvelteKit 资源）
                                    /healthz      → 健康检查
                                    / 及其余 GET   → 200.html（SPA 兜底）
                 │
                 └──▶ Neo4j(7687) / PostgreSQL(5432) / Redis(6379)   ← docker，仅 127.0.0.1
```

## 常用命令

```bash
pm2 status
pm2 logs ontic
pm2 restart ontic      # 改 .env 后必须重启
pm2 startup && pm2 save  # 首次部署开启开机自启

docker compose ps        # 依赖服务状态

# 更新代码
cd /root/ontic && git pull && sudo bash scripts/deploy.sh
```

## 注意

- 部署完成后在「阿里云 ECS 控制台 → 安全组」放行入方向 TCP `${APP_PORT}`；依赖服务端口（7687/7474/5432/6379）已只绑本机，**无需放行**。
- 生产上线前务必改 `docker-compose.yml` 里的默认密码（neo4j/postgres/redis），并同步 `backend/.env`。

## 后端待实现（TODO）

部署脚本已把这些服务跑起来、配置位也留好，但**后端代码尚未接入**，接上后即可切换：

1. **PostgreSQL 镜像库**——`db.py` 目前是 `aiosqlite`，`db_path` 是 SQLite 文件路径；切 PG 需替换这一层（`db.py` 注释里标记的「唯一替换点」），并改 `db_migrations.py` / 各 domain 的 SQL 方言与 `aiosqlite.Connection` 类型标注。
2. **pgvector 向量检索**——`config.vector_backend` 已支持 `pgvector`，但无实现，当前只能 `none`。
3. **Redis**——仅 `rate_limit.py` 提到「多 worker 需换 Redis」，尚无配置与实现。

## 系统要求

- Ubuntu 20.04+（推荐 22.04/24.04）；Debian 需自行准备 Python 3.12+
- Node.js 18+（推荐 20+）
- Python 3.12+（脚本自动安装）
- Docker + compose 插件（脚本自动安装）
