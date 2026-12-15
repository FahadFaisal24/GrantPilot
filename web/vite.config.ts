import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Server build: the UI calls /api/* (in development Vite forwards it to the FastAPI backend).
// Static build (VITE_STATIC=1, GitHub Pages): relative base path, and the backend runs in the browser.
export default defineConfig({
  base: process.env.VITE_STATIC === '1' ? './' : '/',
  plugins: [react()],
  worker: { format: 'es' },
  server: {
    proxy: { '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true } },
  },
})
