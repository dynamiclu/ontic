/**
 * Ontic · PM2 配置（手动部署用）
 *  ----------------------------------------------------------------------------
 *  单端口一体化：FastAPI 直接托管 frontend/build 静态文件 + API，一个端口对外。
 *  前置：backend/.venv 已建好、frontend/build 已构建、backend/.env 已配置。
 *
 *  用法：
 *    pm2 start ecosystem.config.cjs          # 启动（默认 8000 端口）
 *    APP_PORT=9000 pm2 start ecosystem.config.cjs   # 自定义端口
 *    pm2 save && pm2 startup                 # 开机自启
 *
 *  注意：scripts/deploy.sh 也会生成同名文件并覆盖本文件；二者选其一即可。
 */
'use strict';

const path = require('path');

const APP_DIR = __dirname;
const APP_PORT = process.env.APP_PORT || '8000';

module.exports = {
  apps: [
    {
      name: 'ontic',
      // 直接用 venv 里的 Python，interpreter 设 none，避免 pm2 当成 node 脚本。
      script: path.join(APP_DIR, 'backend', '.venv', 'bin', 'python'),
      args: `-m uvicorn ontic.main:app --host 0.0.0.0 --port ${APP_PORT}`,
      // cwd 必须是 backend：.env 与 ./data/ontic.db 等相对路径都从这解析。
      cwd: path.join(APP_DIR, 'backend'),
      interpreter: 'none',
      env: {
        PYTHONPATH: path.join(APP_DIR, 'backend'),
        PYTHONUNBUFFERED: '1',
        APP_PORT,
      },
      autorestart: true,
      max_restarts: 10,
      max_memory_restart: '500M',
      out_file: path.join(APP_DIR, 'logs', 'backend.out.log'),
      error_file: path.join(APP_DIR, 'logs', 'backend.err.log'),
      merge_logs: true,
      time: true,
    },
  ],
};
