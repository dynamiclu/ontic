import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [sveltekit()],
  server: {
    proxy: {
      '/ontic/api': 'http://localhost:8000',
      '/ontic/healthz': 'http://localhost:8000'
    }
  }
});
