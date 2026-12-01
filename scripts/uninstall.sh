#!/usr/bin/env bash
# =============================================================================
#  Ontic · 极简卸载
#  ----------------------------------------------------------------------------
#  - 停止 PM2 应用进程
#  - 停止依赖服务容器（Neo4j / PostgreSQL / Redis，默认保留数据卷）
#  - 清理生态配置 + 临时构建产物（venv / node_modules / build）
#  - 保留：源代码、backend/.env、日志目录、docker 数据卷
#
#  用法：
#    sudo bash scripts/uninstall.sh            # 停应用 + 依赖服务 + 清理临时文件
#    sudo bash scripts/uninstall.sh --purge    # 连同 backend/.env / 日志 / docker 数据卷一起删
# =============================================================================
set -euo pipefail

APP_DIR="${APP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
PM2_APP="ontic"
PURGE=false
for arg in "$@"; do
  case "${arg}" in
    --purge) PURGE=true ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "未知参数：${arg}"; exit 1 ;;
  esac
done

if [[ $EUID -ne 0 ]]; then
  echo "请用 root 运行：sudo bash $0"
  exit 1
fi

# 1. 停 PM2 应用进程
if command -v pm2 >/dev/null 2>&1; then
  pm2 delete "${PM2_APP}" 2>/dev/null || true
  pm2 save >/dev/null 2>&1 || true
  echo "  ✓ PM2 应用 ${PM2_APP} 已停止"
else
  echo "  (pm2 未安装，跳过)"
fi

# 2. 停依赖服务容器（默认保留数据卷）
if command -v docker >/dev/null 2>&1; then
  if docker compose version >/dev/null 2>&1; then
    COMPOSE="docker compose"
  elif command -v docker-compose >/dev/null 2>&1; then
    COMPOSE="docker-compose"
  else
    COMPOSE=""
  fi
  if [[ -n "${COMPOSE}" && -f "${APP_DIR}/docker-compose.yml" ]]; then
    if $PURGE; then
      $COMPOSE -f "${APP_DIR}/docker-compose.yml" down -v >/dev/null 2>&1 || true
      echo "  ✓ 依赖服务容器已停止，数据卷已删除"
    else
      $COMPOSE -f "${APP_DIR}/docker-compose.yml" down >/dev/null 2>&1 || true
      echo "  ✓ 依赖服务容器已停止（数据卷保留）"
    fi
  fi
else
  echo "  (docker 未安装，跳过依赖服务)"
fi

# 3. 清理临时/构建产物
[[ -f "${APP_DIR}/ecosystem.config.cjs" ]] && rm -f "${APP_DIR}/ecosystem.config.cjs"
[[ -d "${APP_DIR}/backend/.venv"        ]] && rm -rf "${APP_DIR}/backend/.venv"
[[ -d "${APP_DIR}/frontend/node_modules" ]] && rm -rf "${APP_DIR}/frontend/node_modules"
[[ -d "${APP_DIR}/frontend/build"        ]] && rm -rf "${APP_DIR}/frontend/build"
[[ -d "${APP_DIR}/frontend/.svelte-kit"  ]] && rm -rf "${APP_DIR}/frontend/.svelte-kit"

# 4. --purge：连 .env 与日志一起删
if $PURGE; then
  [[ -f "${APP_DIR}/backend/.env" ]] && rm -f "${APP_DIR}/backend/.env"
  [[ -d "/var/log/ontic"       ]] && rm -rf /var/log/ontic
  echo "  ✓ --purge：已删除 backend/.env 与 /var/log/ontic"
else
  echo "  保留 backend/.env / 日志（如需一并删除请加 --purge）"
fi

echo
echo "✅ 卸载完成"
echo "   如需删除整个项目目录：rm -rf ${APP_DIR}"
