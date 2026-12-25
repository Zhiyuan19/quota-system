import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// vite.config.js 由 Node 加载，process 在此合法；但 eslint.config.js 只声明了
// globals.browser，故在此显式放行。
/* global process */

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    proxy: {
      '/api': {
        // 默认仍是本机 8000，日常开发行为完全不变。
        // quota/e2e 用 VITE_API_TARGET 把它指向隔离后端（独立 DATA_DIR 的副本库），
        // 这样浏览器里的前端与真后端同源同代理语义，而写的是副本、不碰真实数据。
        // 注意：只有 shell / CLI 传入的环境变量有效 —— .env 文件在 config 求值之后才加载。
        target: process.env.VITE_API_TARGET || 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
  optimizeDeps: {
    include: [
      'react',
      'react-dom',
      'react-dom/client',
      'react-router-dom',
      'antd',
      '@ant-design/icons',
      'axios',
    ],
  },
})
