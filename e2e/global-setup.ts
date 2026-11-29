/**
 * One-time setup for the e2e run (AC coverage for the deployed stack):
 * a throwaway Postgres database (`cain_e2e`) filled with obviously synthetic demo content through the real
 * pipeline + the fake model provider, and a fresh production build of the SPA (the API serves web/dist).
 *
 * Nothing here touches the `cain` database or the network: `cain demo seed` serves a local mini-site of
 * "(sample)" sources on 127.0.0.1 and runs the queue until idle with CAIN_LLM_PROVIDER=fake.
 */
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import type { APIRequestContext, Locator, Page } from '@playwright/test'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const REPO = path.resolve(HERE, '..')

export const E2E_DB = 'cain_e2e'
export const PORT = 9700
export const BASE_URL = `http://127.0.0.1:${PORT}`
export const E2E_ENV: Record<string, string> = {
  CAIN_DATABASE_URL: `postgresql://cain:cain@127.0.0.1:55433/${E2E_DB}`,
  CAIN_LLM_PROVIDER: 'fake',
  CAIN_ADMIN_TOKEN: 'e2e-token',
}

function run(command: string, args: string[], cwd: string): void {
  process.stdout.write(`[e2e] ${cwd}$ ${command} ${args.join(' ')}\n`)
  execFileSync(command, args, { cwd, stdio: 'inherit', env: { ...process.env, ...E2E_ENV } })
}

function newestMtime(dir: string): number {
  let newest = 0
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name)
    const mtime = entry.isDirectory() ? newestMtime(full) : fs.statSync(full).mtimeMs
    if (mtime > newest) newest = mtime
  }
  return newest
}

/** True when the SPA build the server mounted is older than the sources it was built from. */
function webSourcesAreNewer(): boolean {
  const index = path.join(REPO, 'web', 'dist', 'index.html')
  if (!fs.existsSync(index)) return true
  const built = fs.statSync(index).mtimeMs
  const sources = [path.join(REPO, 'web', 'index.html'), path.join(REPO, 'web', 'src')]
    .filter((p) => fs.existsSync(p))
    .map((p) => (fs.statSync(p).isDirectory() ? newestMtime(p) : fs.statSync(p).mtimeMs))
  return sources.some((mtime) => mtime > built)
}

export default async function globalSetup(): Promise<void> {
  if (!fs.existsSync(path.join(REPO, 'web', 'package.json'))) {
    throw new Error(`e2e: repo root not found from ${HERE}`)
  }

  // 1. The API mounts web/dist when it boots (and the webServer command builds it), so a rebuild here
  //    only happens when the checked-out sources are newer than the build the server is serving.
  if (webSourcesAreNewer()) run('pnpm', ['--dir', '../web', 'exec', 'vite', 'build'], HERE)

  // 2. Throwaway database. DROP ... WITH (FORCE) so a leftover connection from an aborted run can't block it.
  const psql = (sql: string): void => run('docker', ['exec', 'cain-pg', 'psql', '-U', 'cain', '-c', sql], REPO)
  psql(`DROP DATABASE IF EXISTS ${E2E_DB} WITH (FORCE)`)
  psql(`CREATE DATABASE ${E2E_DB}`)

  // 3. Schema, glossary terms, and the synthetic demo corpus (real pipeline, fake models).
  const server = path.join(REPO, 'server')
  run('uv', ['run', 'cain', 'db', 'migrate'], server)
  run('uv', ['run', 'cain', 'glossary', 'seed'], server)
  run('uv', ['run', 'cain', 'demo', 'seed', '--json'], server)

  // 4. The API is already running (webServer boots before global setup) and came up without a
  //    database; wait until its pool sees the seeded one before any test clicks anything.
  await waitForHealthy()
}

/** The API reports 503 while the pool has no database; after seeding it must answer 200. */
async function waitForHealthy(timeoutMs = 60_000): Promise<void> {
  const deadline = Date.now() + timeoutMs
  let last = 'no response'
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`${BASE_URL}/api/health`)
      if (res.ok) return
      last = `HTTP ${res.status}`
    } catch (err) {
      last = String(err)
    }
    await new Promise((resolve) => setTimeout(resolve, 1000))
  }
  throw new Error(`e2e: the API never became healthy against ${E2E_DB} (last: ${last})`)
}

// ── shared lookup helpers for the specs (no side effects on import) ──────────────────────────

export interface StoryCard {
  id: string
  title_en: string
  title_zh: string | null
  mode: string
  source: { id: string; name: string }
}

/** Published demo stories: `demo_lab` has full rights (zh+en segments), `demo_notes` is summary_only. */
export async function demoStories(request: APIRequestContext): Promise<{ lab: StoryCard; notes: StoryCard }> {
  const res = await request.get('/api/latest?limit=20')
  if (!res.ok()) throw new Error(`cain demo seed content missing: /api/latest -> ${res.status()}`)
  const items = (await res.json()).items as StoryCard[]
  const lab = items.find((i) => i.source.id === 'demo_lab' && i.mode === 'full')
  const notes = items.find((i) => i.source.id === 'demo_notes')
  if (!lab) throw new Error('no published demo_lab (full rights) story in /api/latest')
  if (!notes) throw new Error('no published demo_notes (summary_only) story in /api/latest')
  return { lab, notes }
}

/** Every published full-rights demo story (source `demo_lab`), newest first. */
export async function demoLabArticles(request: APIRequestContext): Promise<StoryCard[]> {
  const res = await request.get('/api/latest?limit=20')
  if (!res.ok()) throw new Error(`/api/latest -> ${res.status()}`)
  const items = (await res.json()).items as StoryCard[]
  const labs = items.filter((i) => i.source.id === 'demo_lab' && i.mode === 'full')
  if (labs.length === 0) throw new Error('no published demo_lab (full rights) story in /api/latest')
  return labs
}

/** Whitespace-free text for leak comparisons (JSON spacing and HTML wrapping must not matter). */
export function compact(text: string): string {
  return text.replace(/\s+/g, '')
}

/**
 * Put the reader into Chinese with vocabulary highlights on (VOC-05). The demo term annotations are
 * learning-only, so their triggers only exist once "Mandarin highlights" is on and the 中文 layer shows.
 */
export async function showChineseHighlights(page: Page): Promise<Locator> {
  const learning = page.getByTestId('toggle-learning')
  if ((await learning.getAttribute('aria-checked')) !== 'true') await learning.click()
  const zhTab = page.getByTestId('lang-tab-zh')
  if (await zhTab.isVisible().catch(() => false)) await zhTab.click()
  const firstTrigger = page
    .getByTestId('reading-view')
    .locator('[data-segment-id] button[aria-haspopup="dialog"]')
    .first()
  await firstTrigger.waitFor({ state: 'visible' })
  return firstTrigger
}


