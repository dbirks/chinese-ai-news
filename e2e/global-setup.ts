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
import { expect, type APIRequestContext, type Locator, type Page } from '@playwright/test'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const REPO = path.resolve(HERE, '..')

export const E2E_DB = 'cain_e2e'
export const PORT = 9700
export const BASE_URL = `http://127.0.0.1:${PORT}`
export const E2E_ADMIN_TOKEN = 'e2e-token'

export const E2E_ENV: Record<string, string> = {
  CAIN_DATABASE_URL: `postgresql://cain:cain@127.0.0.1:55433/${E2E_DB}`,
  CAIN_LLM_PROVIDER: 'fake',
  CAIN_ADMIN_TOKEN: E2E_ADMIN_TOKEN,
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
  // Via psycopg (already a server dependency) so it works against the local `cain-pg` container and CI's service alike.
  const adminUrl = process.env.CAIN_E2E_ADMIN_URL ?? 'postgresql://cain:cain@127.0.0.1:55433/postgres'
  const psql = (sql: string): void =>
    run('uv', ['run', 'python', '-c',
      'import sys, psycopg; c = psycopg.connect(sys.argv[1], autocommit=True); c.execute(sys.argv[2])',
      adminUrl, sql], path.join(REPO, 'server'))
  psql(`DROP DATABASE IF EXISTS ${E2E_DB} WITH (FORCE)`)
  psql(`CREATE DATABASE ${E2E_DB}`)

  // 3. Schema, glossary terms, and the synthetic demo corpus (real pipeline, fake models).
  const server = path.join(REPO, 'server')
  run('uv', ['run', 'cain', 'db', 'migrate'], server)
  run('uv', ['run', 'cain', 'glossary', 'seed'], server)
  run('uv', ['run', 'cain', 'demo', 'seed', '--json'], server)
  // A synthetic person profile so /people/:id has something to show (the demo corpus links nobody).
  const e2eUrl = adminUrl.replace(/\/[^/]*$/, `/${E2E_DB}`)
  run('uv', ['run', 'python', '-c',
    'import sys, json, psycopg; c = psycopg.connect(sys.argv[1], autocommit=True); '
    + 'c.execute("INSERT INTO entities (id, kind, name_zh, name_en, profile, status) VALUES (%s, %s, %s, %s, %s, %s) '
    + 'ON CONFLICT (id) DO NOTHING", (sys.argv[2], "person", "示例人物", "Sample Person (e2e)", json.dumps(json.loads(sys.argv[3])), "approved"))',
    e2eUrl, E2E_PERSON_ID, JSON.stringify({
      roles: [{ role: 'Founder', org: 'Example Lab (sample)', as_of: '2026-06', source_url: 'https://example.test/about' }],
      background: {
        text_en: 'Sample Person is a fictional founder used only by the end-to-end tests.',
        source_title: 'Example Lab about page (sample)', source_url: 'https://example.test/about',
        source_lang: 'web', summarized_by: 'sample-model',
        sources: [{ title: 'Example Lab about page (sample)', url: 'https://example.test/about' }],
      },
    })], server)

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

/** The synthetic person global setup inserts (see step 3). */
export const E2E_PERSON_ID = 'ent_e2e_sample_person'

export interface StoryCard {
  id: string
  title_en: string
  title_zh: string | null
  mode: string
  source: { id: string; name: string }
}

/** Published demo stories from one source, newest first (D-038: every one of them is `mode: full`). */
export async function demoArticles(request: APIRequestContext, sourceId: string): Promise<StoryCard[]> {
  const res = await request.get('/api/latest?limit=50')
  if (!res.ok()) throw new Error(`cain demo seed content missing: /api/latest -> ${res.status()}`)
  const items = (await res.json()).items as StoryCard[]
  const found = items.filter((i) => i.source.id === sourceId)
  if (found.length === 0) throw new Error(`no published ${sourceId} story in /api/latest`)
  return found
}

/**
 * Every published full-rights demo story (source `demo_lab`), newest first.
 *
 * `demo_lab` (owned fixture) and `demo_notes` (owner_accepted) are the two `full` sources of the
 * corpus; `demo_limited` is `link_only` — an off source, nothing of it is published — so it can
 * never appear here.
 */
export async function demoLabArticles(request: APIRequestContext): Promise<StoryCard[]> {
  const labs = await demoArticles(request, 'demo_lab')
  if (!labs.every((i) => i.mode === 'full')) throw new Error('a demo_lab story was published below full mode')
  return labs
}

/**
 * One article of an off (`link_only`) source as the admin sees it: a title, no stored text, no
 * public snapshot (D-038: rights are either `full` or the source is off — there is nothing between).
 */
export interface OffArticle {
  id: string
  status: string
  snapshot_id: string | null
  original_title: string
  /**
   * Text of every stored source segment (admin only — never in a public response). For an off
   * source this is empty by design: the extractor never fetches the page at all.
   */
  segments: string[]
}

/** Sign the API request context in as the admin (the e2e token, never a real one). */
export async function adminLogin(request: APIRequestContext): Promise<void> {
  const res = await request.post('/api/admin/login', { data: { token: E2E_ADMIN_TOKEN } })
  if (!res.ok()) throw new Error(`admin login failed: ${res.status()}`)
}

/**
 * The articles of the off demo source, straight from the admin API.
 *
 * Under D-038 an off source publishes nothing, so its items were never fetched: they exist as
 * titles with no stored body text and no snapshot, and must not exist anywhere in public. The
 * source is found by its rights mode rather than hard-coded, so the seed may rename it.
 */
export async function demoOffArticles(request: APIRequestContext): Promise<OffArticle[]> {
  await adminLogin(request)
  const sourceId = await offSourceId(request)
  const list = await request.get(`/api/admin/articles?source=${sourceId}&limit=50`)
  if (!list.ok()) throw new Error(`/api/admin/articles?source=${sourceId} -> ${list.status()}`)
  const items = (await list.json()).items as { id: string; original_title: string }[]
  if (items.length === 0) throw new Error(`cain demo seed produced no ${sourceId} articles`)

  const out: OffArticle[] = []
  for (const item of items) {
    const detail = await request.get(`/api/admin/articles/${item.id}`)
    if (!detail.ok()) throw new Error(`/api/admin/articles/${item.id} -> ${detail.status()}`)
    const body = await detail.json()
    const segments: string[] = []
    for (const revision of body.revisions ?? []) {
      for (const segment of revision.segments ?? []) segments.push(String(segment.text ?? ''))
    }
    out.push({
      id: item.id,
      status: String(body.article.status ?? ''),
      snapshot_id: body.article.current_snapshot_id ?? null,
      original_title: String(body.article.original_title ?? item.original_title ?? ''),
      segments: segments.filter((s) => s.trim() !== ''),
    })
  }
  return out
}

/**
 * The demo corpus's `link_only` source: `demo_limited` when the seed still calls it that, otherwise
 * whichever source is off.
 */
export async function offSourceId(request: APIRequestContext): Promise<string> {
  const res = await request.get('/api/admin/sources')
  if (!res.ok()) throw new Error(`/api/admin/sources -> ${res.status()}`)
  const rows = ((await res.json()).sources ?? []) as { id: string; rights_mode: string }[]
  const off = rows.filter((s) => s.rights_mode === 'link_only')
  const chosen = off.find((s) => s.id === 'demo_limited') ?? off[0]
  if (!chosen) throw new Error('the demo seed has no link_only source for the rights spec')
  return chosen.id
}

/** Whitespace-free text for leak comparisons (JSON spacing and HTML wrapping must not matter). */
export function compact(text: string): string {
  return text.replace(/\s+/g, '')
}

/** Enable highlights and show the original Chinese so seeded annotations are reachable. */
export async function showChineseHighlights(page: Page): Promise<Locator> {
  await expect(page.getByTestId('reading-view')).toBeVisible()
  const zh = page.getByTestId('toggle-zh')
  if ((await zh.getAttribute('aria-checked')) !== 'true') await zh.click()
  const learning = page.getByTestId('toggle-learning')
  if ((await learning.getAttribute('aria-checked')) !== 'true') await learning.click()
  const firstTrigger = page.getByTestId('reading-view')
    .locator('[data-segment-id] button[aria-haspopup="dialog"]').first()
  await firstTrigger.waitFor({ state: 'visible' })
  return firstTrigger
}
