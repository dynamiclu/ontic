# Ontic · 部署手册（阿里云 ECS / Alibaba Cloud Linux 3）

> 单端口一体化：FastAPI 直接托管 **前端静态产物（frontend/build）+ API**，一个进程一个端口，
> 由 **PM2** 守护，无需 nginx。整站挂在 **`/ontic`** 子路径下。
>
> 本文针对 **Alibaba Cloud Linux 3（OpenAnolis / RHEL 系，`dnf`/`yum`）** 的手动部署。
> 项目里的 `scripts/deploy.sh` 只支持 Ubuntu/Debian（走 apt + deadsnakes），本机是 Alinux，请按本文手动来。

---

## 0. 概览

```
浏览器 ──HTTP──▶ uvicorn :8000（PM2 守护）
                     ├── /ontic/api/*      → FastAPI 业务 API
                     ├── /ontic/healthz    → 健康检查
                     ├── /ontic/_app/*     → SvelteKit 静态资源
                     ├── /ontic/...        → 200.html（SPA 兜底）
                     └── /                → 307 跳转 /ontic/
```

- 项目目录（示例）：`/root/git/ontic`，下文用 `APP_DIR` 指代。
- 对外端口：`8000`（可用 `APP_PORT` 覆盖）。
- 入口地址：`http://<公网IP>:8000/ontic/`
- 健康检查：`curl http://127.0.0.1:8000/ontic/healthz` → `{"status":"ok",...}`

| 组件 | 版本要求 | 用途 |
| --- | --- | --- |
| Python | **3.11+** | 后端 |
| Node.js | **20+** | 构建前端 |
| PM2 | 最新 | 进程守护 |
| Docker（可选） | — | 仅当接 Neo4j/PostgreSQL/Redis 时才需要 |

> 本项目当前零配置默认是 **SQLite + 内存图后端**，本地跑不需要 Docker。

---

## 1. 首次部署

### 1.1 上传代码

```bash
# 本机执行，把项目上传到服务器（.venv / node_modules / .env / build 会被 .gitignore 排除，不会传）
rsync -av --delete \
  --exclude='backend/.venv' --exclude='frontend/node_modules' \
  --exclude='backend/.env' --exclude='frontend/build' \
  /path/to/ontic/ root@<服务器IP>:/root/git/ontic/
```

> 如果项目已通过 `git` 同步到服务器，直接 `cd /root/git/ontic && git pull` 即可。

### 1.2 安装 Python 3.11

```bash
yum install -y python3.11
python3.11 --version          # 应显示 3.11.x
python3.11 -m ensurepip --upgrade   # 确保有 pip（一般自带）
```

### 1.3 安装 Node.js 20+ 与 PM2

```bash
# Node 20（NodeSource，RHEL8/Alinux3 兼容）
curl -fsSL https://rpm.nodesource.com/setup_20.x | bash -
yum install -y nodejs

node --version                # 应 >= 20

# PM2
npm install -g pm2
```

### 1.4 安装后端依赖

```bash
cd "$APP_DIR"
python3.11 -m venv backend/.venv
backend/.venv/bin/pip install --upgrade pip
backend/.venv/bin/pip install -e "backend"
```

> 用 Neo4j 图后端再加 `[neo4j]`：`pip install -e "backend[neo4j]"`。

### 1.5 配置后端环境变量

```bash
cd "$APP_DIR"
cp .env.example backend/.env
vi backend/.env
```

至少确认/修改这几项（**不要用本地那份 `.env`——里面是本地密钥**）：

```ini
ONTIC_BASE_PATH=/ontic              # 子路径，与前端一致，一般不动
ONTIC_LLM_API_KEY=sk-xxx           # 阿里云百炼 key
ONTIC_BOOTSTRAP_ADMIN_EMAIL=admin@ontic.local
ONTIC_BOOTSTRAP_ADMIN_PASSWORD=改成强密码
ONTIC_AUTH_JWT_SECRET=换成随机长字符串
```

### 1.6 构建前端

```bash
cd "$APP_DIR/frontend"
npm install
npm run build                     # 产出 frontend/build（含 200.html + _app）
cd "$APP_DIR"
```

> 这一步必须做：FastAPI 托管的是 `frontend/build`，不是前端源码。

### 1.7 启动 PM2

```bash
cd "$APP_DIR"
mkdir -p logs
pm2 start ecosystem.config.cjs    # 默认 8000；自定义端口：APP_PORT=9000 pm2 start ...
pm2 save                          # 记住当前进程列表
pm2 startup                       # 按它输出的提示再执行一行，完成开机自启
```

验证：

```bash
curl -fsS http://127.0.0.1:8000/ontic/healthz
pm2 status
pm2 logs ontic --lines 30 --nostream
```

### 1.8 放行安全组

在「阿里云 ECS 控制台 → 安全组」放行入方向 TCP **8000**（或你的 `APP_PORT`）。

---

## 2. 更新代码（重点：改了什么，就做什么）

`git pull` 后，**`.venv` / `node_modules` / `backend/.env` / `frontend/build` 都不会自动更新**（它们在 `.gitignore` 里），
所以要根据“改了什么”来补对应步骤。

| 变更类型 | 需要执行的命令 |
| --- | --- |
| 仅后端 Python 代码 | `pm2 restart ontic` |
| 后端依赖变更（`backend/pyproject.toml`） | `pip install -e "backend"` → `pm2 restart ontic` |
| 仅前端源码（`frontend/src/**`） | `npm run build`（静态文件，可不必重启；保险起见也 restart） |
| 前端依赖变更（`frontend/package.json`） | `npm install` → `npm run build` |
| `backend/.env` 配置变更 | `pm2 restart ontic` |
| `ecosystem.config.cjs` 变更（如端口/路径） | `pm2 delete ontic` → `pm2 start ecosystem.config.cjs` → `pm2 save` |

### 2.1 标准全量更新流程

不确定改了啥就按下面“全量”走一遍，多执行无害：

```bash
cd "$APP_DIR"
git pull

# ① 后端依赖（pyproject.toml 有变才必须；执行无害）
backend/.venv/bin/pip install -e "backend"

# ② 前端依赖 + 重新构建
cd frontend
npm install
npm run build
cd "$APP_DIR"

# ③ 重启后端进程（加载新的 Python 代码 / .env）
pm2 restart ontic

# ④ 验证
curl -fsS http://127.0.0.1:8000/ontic/healthz
pm2 logs ontic --lines 30 --nostream
```

### 2.2 只改了后端代码（最常见）

```bash
cd "$APP_DIR" && git pull
pm2 restart ontic
curl -fsS http://127.0.0.1:8000/ontic/healthz
```

### 2.3 只改了前端代码

```bash
cd "$APP_DIR/frontend" && git pull
npm run build
# 静态文件从磁盘实时读取，一般无需重启；如页面异常再执行：
# pm2 restart ontic
```

### 2.4 改动了 `ecosystem.config.cjs`（端口/路径等）

> ⚠️ 关键：`pm2 restart ontic` **不会**重新读取配置文件，它沿用启动时的旧参数。
> 改了配置必须 `delete` 后重新 `start`。

```bash
cd "$APP_DIR"
pm2 delete ontic
pm2 start ecosystem.config.cjs
pm2 save
```

---

## 3. 常用运维命令

```bash
pm2 status                          # 进程状态
pm2 logs ontic                      # 实时日志（Ctrl+C 退出）
pm2 logs ontic --lines 50 --nostream   # 只看最近 50 行
pm2 restart ontic                   # 重启（改后端代码 / .env 后）
pm2 stop ontic                      # 停止
pm2 delete ontic                    # 从 pm2 移除（改端口/配置文件后重新 start）
pm2 save                            # 保存进程列表
pm2 monit                           # 实时资源监控
```

端口/进程排查：

```bash
ss -lntp | grep 8000                # 看 8000 被谁占用
lsof -i :8000                       # 同上（若装了 lsof）
```

---

## 4. 回滚

```bash
cd "$APP_DIR"
git log --oneline -5                # 找上一次正常的提交
git checkout <commit> -- .          # 回滚到某个提交（或 git revert / git reset --hard）

# 回滚后按第 2 节的“全量更新流程”重新 build + restart
pm2 restart ontic
```

> 更稳妥：直接 `git reset --hard <commit>` 后再走一次全量流程。

---

## 5. 故障排查

| 现象 | 原因 / 处理 |
| --- | --- |
| `pip install` 报 `requires a different Python: 3.x not in '>=3.11'` | venv 用了旧 Python，删掉重建：`rm -rf backend/.venv && python3.11 -m venv backend/.venv` |
| `python3.11: command not found` | 没装 3.11：`yum install -y python3.11` |
| `No module named ensurepip` | `python3.11 -m ensurepip --upgrade` |
| pip 编译 C 扩展报缺 `gcc`/头文件 | `yum install -y gcc python3.11-devel` |
| 8000 端口被占用 | `ss -lntp \| grep 8000`，`kill <pid>` 或换 `APP_PORT` |
| 前端页面 404 / 资源 404 | `frontend/build` 没构建或版本不对：`cd frontend && npm run build` |
| 访问根 `/` 正常但 `/ontic/` 打不开 | 确认 `backend/.env` 的 `ONTIC_BASE_PATH=/ontic` 与前端 `svelte.config.js` 的 `base` 一致 |
| `npm run build` 报 `ERR_MODULE_NOT_FOUND ... node_modules/dist/node/cli.js` | `node_modules/.bin` 符号链接坏了：`rm -rf node_modules && npm install`（或 `node node_modules/vite/bin/vite.js build` 临时绕过） |
| 健康检查路径错误 | 现在健康检查在 `/ontic/healthz`，不是旧的 `/healthz` |

---

## 6. 关键文件

```
ecosystem.config.cjs      # PM2 配置（路径用 __dirname 自动解析，端口 APP_PORT 可覆盖）
backend/.venv/            # 后端虚拟环境（服务器上自建，不入 git）
backend/.env              # 后端配置（含密钥，不入 git，从 .env.example 复制）
frontend/build/           # 前端构建产物（npm run build 生成，不入 git）
logs/                     # PM2 日志（不入 git）
```

---

## 7. 一键更新脚本（可选）

把下面存成 `scripts/update.sh` 并 `chmod +x`，以后更新直接 `bash scripts/update.sh`：

```bash
#!/usr/bin/env bash
set -euo pipefail
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$APP_DIR"

git pull

# 后端依赖 + 前端依赖/构建（多执行无害）
backend/.venv/bin/pip install -e "backend"
( cd frontend && npm install && npm run build )

# 重启并验证
pm2 restart ontic
sleep 2
curl -fsS http://127.0.0.1:8000/ontic/healthz && echo " · 更新完成 ✓"
```
