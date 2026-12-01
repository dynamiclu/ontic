#!/usr/bin/env bash
# =============================================================================
#  Ontic · 极简部署（单端口一体化，参考 bayeragent）
#  ----------------------------------------------------------------------------
#  架构：
#    应用  —— FastAPI 直接托管 frontend/build 静态文件 + API，一个端口对外，PM2 守护；
#    依赖  —— Neo4j / PostgreSQL / Redis 走项目自带 docker-compose.yml（仅本机可访问）。
#
#  环境分工：
#    线上  —— 图后端 Neo4j；镜像库/向量/Redis 尚未在后端实现，仍 SQLite + none（见文末 TODO）
#    本地  —— 零配置开发，SQLite + 内存图后端，无需任何容器
#
#  用法（在项目根目录，root 下执行）：
#    sudo bash scripts/deploy.sh                        # 默认 8000 端口
#    sudo APP_PORT=9000 bash scripts/deploy.sh          # 自定义端口
#    sudo LLM_API_KEY=sk-xxx bash scripts/deploy.sh     # 注入百炼 API Key
#
#  卸载：
#    sudo bash scripts/uninstall.sh
# =============================================================================
set -euo pipefail

APP_DIR="${APP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
APP_PORT="${APP_PORT:-8000}"
LOG_DIR="${LOG_DIR:-/var/log/ontic}"
PM2_APP="ontic"

# ============================== 前置检查 ==============================
if [[ $EUID -ne 0 ]]; then
  echo "请用 root 运行：sudo bash $0"
  exit 1
fi
if ! command -v node >/dev/null 2>&1; then
  echo "未安装 Node.js，请先安装 Node.js 20+"
  exit 1
fi
node_major="$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)"
if [[ "$node_major" -lt 18 ]]; then
  echo "Node.js 版本过低（当前 ${node_major}，需 18+，建议 20+）。Ubuntu 安装："
  echo "  curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash - && sudo apt-get install -y nodejs"
  exit 1
fi
command -v apt-get >/dev/null || { echo "仅支持 Ubuntu/Debian（其它系统请手动装好 Python 3.12+ 后重跑）"; exit 1; }

echo "==> 项目目录：${APP_DIR}"
echo "==> 端口：    ${APP_PORT}"
echo

# ============================== Python 3.12+ ==============================
# ontic 要求 Python >= 3.12（Ubuntu 22.04 默认 3.10，需 deadsnakes）。
PYTHON_BIN=""

ensure_python() {
  local c
  for c in python3.12 python3.13 python3; do
    if command -v "$c" >/dev/null 2>&1 \
       && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' 2>/dev/null; then
      PYTHON_BIN="$c"
      echo "==> 使用 ${PYTHON_BIN}：$(${PYTHON_BIN} --version)"
      return 0
    fi
  done

  echo "==> 未找到 Python 3.12+，从 deadsnakes PPA 安装（Ubuntu）..."
  apt-get update -y >/dev/null
  apt-get install -y --no-install-recommends software-properties-common >/dev/null
  add-apt-repository -y ppa:deadsnakes/ppa >/dev/null
  apt-get update -y >/dev/null
  apt-get install -y --no-install-recommends python3.12 python3.12-venv python3.12-dev >/dev/null
  command -v python3.12 >/dev/null || { echo "!! 安装 python3.12 失败，请手动安装后重跑"; exit 1; }
  PYTHON_BIN="python3.12"
  echo "==> 使用 python3.12"
}
ensure_python

# ============================== 系统依赖 ==============================
echo "==> 安装系统依赖"
apt-get update -y >/dev/null
apt-get install -y --no-install-recommends \
  "${PYTHON_BIN}-venv" "${PYTHON_BIN}-dev" build-essential \
  curl ca-certificates gnupg >/dev/null

# ============================== Docker（仅依赖服务用） ==============================
install_docker() {
  if command -v docker >/dev/null 2>&1; then
    echo "==> 已检测到 Docker：$(docker --version)"
    return 0
  fi
  echo "==> 安装 Docker（阿里云镜像源）..."
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://mirrors.aliyun.com/docker-ce/linux/ubuntu/gpg \
    | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
  chmod a+r /etc/apt/keyrings/docker.gpg
  local codename
  codename="$(. /etc/os-release && echo "${VERSION_CODENAME:-${UBUNTU_CODENAME:-}}")"
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://mirrors.aliyun.com/docker-ce/linux/ubuntu ${codename} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -y >/dev/null
  apt-get install -y --no-install-recommends \
    docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin >/dev/null
  systemctl enable --now docker
  echo "==> Docker 安装完成"
}
install_docker

if docker compose version >/dev/null 2>&1; then
  COMPOSE="docker compose"
elif command -v docker-compose >/dev/null 2>&1; then
  COMPOSE="docker-compose"
else
  echo "!! 未找到 docker compose（v2 插件或 docker-compose）"; exit 1
fi

# ============================== 依赖服务 ==============================
echo "==> 启动依赖服务（Neo4j / PostgreSQL / Redis）"
systemctl enable --now docker >/dev/null 2>&1 || true
$COMPOSE -f "${APP_DIR}/docker-compose.yml" up -d

echo -n "==> 等待 Neo4j 就绪"
for i in $(seq 1 45); do
  if curl -sS --max-time 2 -o /dev/null http://127.0.0.1:7474/ 2>/dev/null; then
    echo " ✓"
    break
  fi
  echo -n "."
  sleep 2
  if [[ $i -eq 45 ]]; then
    echo " （超时，可能仍在拉镜像/启动，稍后可用 $COMPOSE ps 查看）"
  fi
done

# ============================== PM2 ==============================
if ! command -v pm2 >/dev/null 2>&1; then
  echo "==> 安装 PM2"
  npm install -g pm2 --silent
fi

# ============================== 后端 ==============================
echo "==> 安装后端依赖"
VENV="${APP_DIR}/backend/.venv"
[[ -x "${VENV}/bin/python" ]] || "${PYTHON_BIN}" -m venv "${VENV}"
"${VENV}/bin/pip" install -q --upgrade pip
# [neo4j] extra：装上 neo4j 图驱动（pyproject 里的可选依赖）
"${VENV}/bin/pip" install -q "${APP_DIR}/backend[neo4j]"

# ============================== 前端 ==============================
echo "==> 构建前端（产出 frontend/build，由 FastAPI 托管）"
(
  cd "${APP_DIR}/frontend"
  npm install --no-audit --no-fund
  npm run build
)

# ============================== .env ==============================
ENV_FILE="${APP_DIR}/backend/.env"
if [[ ! -f "${ENV_FILE}" ]]; then
  [[ -f "${APP_DIR}/.env.example" ]] || { echo "!! 缺少 .env.example"; exit 1; }
  cp "${APP_DIR}/.env.example" "${ENV_FILE}"

  jwt_secret="$(openssl rand -hex 32)"
  admin_email="${ADMIN_EMAIL:-admin@ontic.local}"
  admin_password="${ADMIN_PASSWORD:-$(openssl rand -base64 18 | tr -dc 'A-Za-z0-9' | head -c 16)}"

  sed -i "s|^ONTIC_AUTH_JWT_SECRET=.*|ONTIC_AUTH_JWT_SECRET=${jwt_secret}|" "${ENV_FILE}"
  sed -i "s|^ONTIC_BOOTSTRAP_ADMIN_EMAIL=.*|ONTIC_BOOTSTRAP_ADMIN_EMAIL=${admin_email}|" "${ENV_FILE}"
  sed -i "s|^ONTIC_BOOTSTRAP_ADMIN_PASSWORD=.*|ONTIC_BOOTSTRAP_ADMIN_PASSWORD=${admin_password}|" "${ENV_FILE}"

  # 线上：图后端接 Neo4j（本机 docker 实例）
  sed -i "s|^ONTIC_GRAPH_BACKEND=.*|ONTIC_GRAPH_BACKEND=neo4j|" "${ENV_FILE}"
  sed -i "s|^ONTIC_NEO4J_URI=.*|ONTIC_NEO4J_URI=bolt://127.0.0.1:7687|" "${ENV_FILE}"

  if [[ -n "${LLM_API_KEY:-}" ]]; then
    sed -i "s|^ONTIC_LLM_API_KEY=.*|ONTIC_LLM_API_KEY=${LLM_API_KEY}|" "${ENV_FILE}"
  fi
  echo "==> 已生成 backend/.env（图后端 Neo4j；管理员：${admin_email}）"
else
  echo "==> 已存在 backend/.env，跳过生成"
fi

# ============================== PM2 启动 ==============================
echo "==> 启动服务（PM2）"
mkdir -p "${LOG_DIR}"
cat > "${APP_DIR}/ecosystem.config.cjs" <<EOF
/**
 * Ontic · PM2 配置（deploy.sh 自动生成，可手动编辑）
 * 单端口：APP_PORT=${APP_PORT}
 */
module.exports = {
  apps: [{
    name: '${PM2_APP}',
    script: '${VENV}/bin/python',
    args: '-m uvicorn ontic.main:app --host 0.0.0.0 --port ${APP_PORT}',
    cwd: '${APP_DIR}/backend',
    interpreter: 'none',
    env: {
      PYTHONPATH: '${APP_DIR}/backend',
      PYTHONUNBUFFERED: '1',
      APP_PORT: '${APP_PORT}',
    },
    autorestart: true,
    max_restarts: 10,
    max_memory_restart: '500M',
    out_file: '${LOG_DIR}/backend.out.log',
    error_file: '${LOG_DIR}/backend.err.log',
    merge_logs: true,
    time: true,
  }],
};
EOF

pm2 delete "${PM2_APP}" >/dev/null 2>&1 || true
pm2 start "${APP_DIR}/ecosystem.config.cjs"
pm2 save >/dev/null

# ============================== 健康检查 ==============================
echo -n "==> 健康检查"
for i in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:${APP_PORT}/ontic/healthz" >/dev/null 2>&1; then
    echo " ✓"
    break
  fi
  echo -n "."
  sleep 1
  if [[ $i -eq 30 ]]; then
    echo " 超时"
    echo "    查看日志：pm2 logs ${PM2_APP} --lines 80"
    exit 1
  fi
done

# ============================== 完成 ==============================
IP="$(curl -fsS --max-time 3 http://100.100.100.200/latest/meta-data/eipv4 2>/dev/null \
  || curl -fsS --max-time 3 http://100.100.100.200/latest/meta-data/public-ipv4 2>/dev/null \
  || echo "<服务器公网IP>")"
ADMIN_EMAIL_SHOWN="$(grep -E '^ONTIC_BOOTSTRAP_ADMIN_EMAIL=' "${ENV_FILE}" | cut -d= -f2-)"
ADMIN_PASSWORD_SHOWN="$(grep -E '^ONTIC_BOOTSTRAP_ADMIN_PASSWORD=' "${ENV_FILE}" | cut -d= -f2-)"

cat <<EOF

✅ 部署完成（单端口一体化）

访问地址：
  http://${IP}:${APP_PORT}/ontic/
健康检查：
  http://${IP}:${APP_PORT}/ontic/healthz
API 前缀：
  http://${IP}:${APP_PORT}/ontic/api/

管理员：
  邮箱：${ADMIN_EMAIL_SHOWN}
  密码：${ADMIN_PASSWORD_SHOWN}

依赖服务（docker，仅绑定 127.0.0.1）：
  Neo4j      bolt://127.0.0.1:7687  http://127.0.0.1:7474
  PostgreSQL 127.0.0.1:5432（pgvector 已就绪，待后端接入）
  Redis      127.0.0.1:6379（待后端接入）

常用命令：
  pm2 status                    # 进程状态
  pm2 logs ${PM2_APP}           # 实时日志
  pm2 restart ${PM2_APP}        # 重启（改 .env 后执行）
  pm2 startup && pm2 save       # 首次部署：开启开机自启
  $COMPOSE -f docker-compose.yml ps   # 依赖服务状态

更新代码：
  cd ${APP_DIR} && git pull && sudo bash scripts/deploy.sh

卸载：
  sudo bash scripts/uninstall.sh

⚠️  1. 在「阿里云 ECS 控制台 -> 安全组」放行入方向 TCP ${APP_PORT}（依赖服务的 7687/7474/5432/6379 无需放行，已只绑本机）。
⚠️  2. 生产上线前务必修改 docker-compose.yml 里的默认密码（neo4j/postgres/redis），并同步 backend/.env。
⚠️  3. TODO（后端尚未实现）：PostgreSQL 镜像库（当前仍 SQLite）、pgvector 向量检索（当前 none）、Redis（当前单进程限流）。
EOF
