import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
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
      '@univerjs/presets',
      '@univerjs/core',
      '@univerjs/ui',
      '@univerjs/sheets',
      '@univerjs/sheets-formula',
      '@univerjs/sheets-ui',
    ],
  },
  build: {
    chunkSizeWarningLimit: 1500,
    rollupOptions: {
      output: {
        // Note: rolldown-vite (Vite 8) requires manualChunks to be a function;
        // the object form is not supported and fails the production build.
        manualChunks(id) {
          if (id.includes('@univerjs') || id.includes('univer')) {
            return 'univer';
          }
        },
      },
    },
  },
})
