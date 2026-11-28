import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

const api = process.env.CAIN_API_URL ?? 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  server: { port: Number(process.env.PORT ?? 5173), strictPort: true, proxy: { '/api': api } },
  preview: { port: Number(process.env.PORT ?? 4173), strictPort: true },
  test: { environment: 'jsdom', include: ['src/**/*.test.{ts,tsx}'] },
})
