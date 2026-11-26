import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      // 本机 8000 常被 FMEA Graph 占用，开发默认代理到 8D API :8001
      '/api': {
        target: process.env.VITE_API_PROXY || 'http://127.0.0.1:8001',
        changeOrigin: true,
      },
      '/health': {
        target: process.env.VITE_API_PROXY || 'http://127.0.0.1:8001',
        changeOrigin: true,
      },
      '/ready': {
        target: process.env.VITE_API_PROXY || 'http://127.0.0.1:8001',
        changeOrigin: true,
      },
    },
  },
})
