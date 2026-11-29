import { defineConfig, devices } from '@playwright/test'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { BASE_URL, E2E_ENV, PORT } from './global-setup'

const HERE = path.dirname(fileURLToPath(import.meta.url))

export default defineConfig({
  testDir: './tests',
  globalSetup: './global-setup.ts',
  fullyParallel: true,
  forbidOnly: true,
  retries: 0,
  workers: 2,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [['list']],
  use: {
    baseURL: BASE_URL,
    trace: 'off',
    video: 'off',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    // The SPA is mounted when this process boots (`_mount_spa` checks web/dist at create_app), so the
    // production build has to happen inside the server command, not only in global setup.
    command: `pnpm --dir ../web exec vite build && uv run cain api --port ${PORT}`,
    cwd: path.resolve(HERE, '../server'),
    env: E2E_ENV,
    // Readiness must not depend on the database: Playwright boots the server *before* global setup
    // seeds cain_e2e, and /api/health answers 503 until a database exists. /api/openapi.json is
    // served without one; global setup then waits for /api/health to go green before any test runs.
    url: `${BASE_URL}/api/openapi.json`,
    reuseExistingServer: false,
    timeout: 120_000,
    stdout: 'ignore',
    stderr: 'ignore',
  },
})
