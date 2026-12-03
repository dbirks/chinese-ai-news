import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

const api = process.env.CAIN_API_URL ?? 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  // D-036: never inline fonts as data: URIs. KingHwa is split into many unicode-range files and the smallest ones
  // fell under Vite's 4 KB inline limit; the CSP (`font-src 'self'`) then blocked them and those characters fell
  // back to another face. Other small assets keep the default behaviour.
  build: { assetsInlineLimit: (file: string) => (/\.(woff2?|ttf|otf)$/i.test(file) ? false : undefined) },
  server: { port: Number(process.env.PORT ?? 5173), strictPort: true, proxy: { '/api': api, '/feed.xml': api, '/rss.xml': api, '^/feeds/.*\.(xml|rss)$': api } },
  preview: { port: Number(process.env.PORT ?? 4173), strictPort: true },
  test: { environment: 'jsdom', include: ['src/**/*.test.{ts,tsx}'] },
})
