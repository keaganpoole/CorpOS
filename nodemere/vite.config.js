// vite.config.js
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'
import profitPreview from './dev/profit/server.mjs'

export default defineConfig({
  plugins: [react(), profitPreview()],
  define: {
    'process.env.TEST_MODE': JSON.stringify(process.env.TEST_MODE),
  },
  server: {
    host: true,
    allowedHosts: ['keagans-pc.tailf0648.ts.net'],
    watch: { ignored: ['**/.studio-tools/**'] },
    port: 5173,
    proxy: {
      '/r/': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/users': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/businesses': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
})
