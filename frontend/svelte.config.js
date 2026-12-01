import adapter from '@sveltejs/adapter-static';
import { vitePreprocess } from '@sveltejs/vite-plugin-svelte';

/** @type {import('@sveltejs/kit').Config} */
const config = {
  preprocess: vitePreprocess(),
  kit: {
    // 整站挂在 /ontic 子路径下（与后端 base_path 对齐）。
    paths: {
      base: '/ontic'
    },
    // 生产部署：纯静态 SPA。前端用 localStorage 存 token、fetch('/ontic/api') 走反向代理，
    // 没有 SSR 依赖，打成静态文件后由 Nginx 单端口托管。
    adapter: adapter({
      pages: 'build',
      assets: 'build',
      fallback: '200.html',
      strict: false
    })
  }
};

export default config;
