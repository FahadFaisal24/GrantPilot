import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// In development the UI calls /api/* and Vite forwards it to the FastAPI backend.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true } },
  },
})
