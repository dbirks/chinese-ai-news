// Entity registry admin (ENT-01/ADM-05): search the registry, create or edit a profile
// (kind, names, aliases, disambiguation note, dated roles) and move it through review status.
// Approval is a separate action and needs evidence — the server refuses to approve a profile
// whose roles carry no https source (cain/admin/entities.py), so this screen never presents
// approval as a checkbox. Name collisions are shown, because that is what the resolver uses to
// decide ambiguity. Every write is reason-gated (AC-25/26) and lands in the editorial audit trail.
//
// Contract: GET /api/admin/entities?q&kind&status&limit → {count, entities:[…]}
//           POST /api/admin/entities               {reason, kind, name_en, name_zh, aliases,
//                                                   disambiguation, profile:{roles:[…]}}
//           PATCH /api/admin/entities/{id}         {reason, …same fields, status?}
//           POST /api/admin/entities/{id}/approve  {reason}
//           POST /api/admin/entities/{id}/retire   {reason}
// These routes ship in the same release as this screen; when the server doesn't answer them the
// screen says so plainly instead of pretending the registry is empty.
import { useState } from 'react'
import { AdminError, adminFetch, errorMessage, trimmed } from './api'
import { PageTitle, Msg, Mono, Badge, Field, SelectField } from './adminShared'
import styles from './admin.module.css'

interface Role { role: string; org: string | null; as_of: string | null; source_url: string | null }
interface Entity {
  id: string
  kind: string
  name_en: string | null
  name_zh: string | null
  aliases: string[]
  disambiguation: string | null
  roles: Role[]
  status: string
  same_name: string[]
}

const KINDS = ['person', 'organization', 'model', 'project', 'place']
const STATUSES = ['unreviewed', 'ambiguous', 'approved', 'retired']
const DATE_RE = /^\d{4}-\d{2}-\d{2}$/

/** Registry rows arrive as {entities} / {items} / a bare array — accept any of them. */
function readList(body: unknown): Entity[] {
  const rows = Array.isArray(body) ? body
    : body && typeof body === 'object'
      ? ((body as { entities?: unknown; items?: unknown }).entities
        ?? (body as { items?: unknown }).items ?? [])
      : []
  return (Array.isArray(rows) ? rows : []).map(normalize)
}

/** Roles live inside the `profile` jsonb (migrations/0001_init.sql). */
function normalize(raw: unknown): Entity {
  const row = (raw ?? {}) as Record<string, unknown> & { profile?: { roles?: unknown } }
  const rolesRaw = Array.isArray(row.profile?.roles) ? row.profile?.roles : []
  return {
    id: String(row.id ?? ''),
    kind: String(row.kind ?? 'person'),
    name_en: strOrNull(row.name_en),
    name_zh: strOrNull(row.name_zh),
    aliases: Array.isArray(row.aliases) ? row.aliases.map(String) : [],
    disambiguation: strOrNull(row.disambiguation),
    roles: rolesRaw.map((r) => {
      const role = (r ?? {}) as Record<string, unknown>
      return {
        role: String(role.role ?? ''),
        org: strOrNull(role.org),
        as_of: strOrNull(role.as_of),
        source_url: strOrNull(role.source_url),
      }
    }),
    status: String(row.status ?? 'unreviewed'),
    same_name: Array.isArray(row.same_name) ? row.same_name.map(String) : [],
  }
}

function strOrNull(value: unknown): string | null {
  if (value === null || value === undefined) return null
  const s = String(value)
  return s === '' ? null : s
}

/** Missing route vs. a real failure: an unlisted endpoint is not the editor's fault. */
function writeError(err: unknown): string {
  if (err instanceof AdminError && err.status === 404) return 'Not available on this server'
  return errorMessage(err)
}

async function post(
  path: string,
  body: Record<string, unknown>,
  method: 'POST' | 'PATCH' = 'POST',
): Promise<Record<string, unknown>> {
  return (await adminFetch(path, { method, body })) as Record<string, unknown>
}

function emptyEntity(): Entity {
  return { id: '', kind: 'person', name_en: null, name_zh: null, aliases: [], disambiguation: null, roles: [], status: 'unreviewed', same_name: [] }
}

export function Entities() {
  const [q, setQ] = useState('')
  const [kind, setKind] = useState('')
  const [status, setStatus] = useState('')
  const [results, setResults] = useState<Entity[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [selected, setSelected] = useState<Entity | null>(null)

  const search = async () => {
    setError(null)
    const params = new URLSearchParams({ limit: '50' })
    if (trimmed(q)) params.set('q', trimmed(q))
    if (kind) params.set('kind', kind)
    if (status) params.set('status', status)
    try {
      setResults(readList(await adminFetch(`/entities?${params.toString()}`)))
      setSelected(null)
    } catch (err) {
      const notFound = err instanceof AdminError && err.status === 404
      setResults(null)
      setError(notFound
        ? 'Not available on this server — the entity endpoints are not on this build.'
        : errorMessage(err))
    }
  }

  return (
    <div>
      <PageTitle>Entities</PageTitle>
      <Msg error={error} ok={notice} />
      <p className={styles.muted}>
        The canonical registry behind person pages and article annotations. Only approved profiles
        are what annotations resolve to, and approval needs a dated role with an https source.
      </p>

      <div className={styles.toolbar}>
        <div className={styles.field}>
          <label className={styles.label} htmlFor="ent-q">Search</label>
          <input
            id="ent-q"
            data-testid="entities-search"
            className={styles.input}
            value={q}
            placeholder="name or alias"
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); void search() } }}
          />
        </div>
        <div className={styles.field}>
          <label className={styles.label} htmlFor="ent-kind">Kind</label>
          <select id="ent-kind" data-testid="entities-kind" className={styles.select} value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="">Any</option>
            {KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
        </div>
        <div className={styles.field}>
          <label className={styles.label} htmlFor="ent-status">Status</label>
          <select id="ent-status" data-testid="entities-status" className={styles.select} value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">Any</option>
            {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </div>
        <button type="button" className={styles.btn} onClick={() => void search()} data-testid="entities-search-btn">Search</button>
        <button type="button" className={styles.btn} onClick={() => setSelected(emptyEntity())} data-testid="entities-new">New entity</button>
      </div>

      {results ? (
        <div className={styles.tableWrap}>
          <table className={styles.table} data-testid="entities-results">
            <thead><tr><th>id</th><th>kind</th><th>names</th><th>aliases</th><th>dated roles</th><th>status</th><th></th></tr></thead>
            <tbody>
              {results.map((e) => (
                <tr key={e.id} data-testid={`entity-row-${e.id}`}>
                  <td><Mono>{e.id}</Mono></td>
                  <td><Mono>{e.kind}</Mono></td>
                  <td>
                    {e.name_en ?? '—'} <span className={styles.muted} lang="zh-Hans">{e.name_zh ?? ''}</span>
                    {e.disambiguation ? <div className={styles.muted}>{e.disambiguation}</div> : null}
                    {e.same_name.length ? (
                      <div className={styles.muted} data-testid={`entity-same-name-${e.id}`}>
                        shares a name with {e.same_name.join(', ')} — the resolver leaves shared names unresolved
                      </div>
                    ) : null}
                  </td>
                  <td className={styles.muted}>{e.aliases.length ? e.aliases.join(', ') : '—'}</td>
                  <td className={styles.muted}>{e.roles.length ? e.roles.map(roleText).join('; ') : '—'}</td>
                  <td><Badge tone={statusTone(e.status)}>{e.status}</Badge></td>
                  <td>
                    <button type="button" className={`${styles.btn} ${styles.btnSm}`} onClick={() => setSelected(e)} data-testid={`entity-edit-${e.id}`}>
                      Edit
                    </button>
                  </td>
                </tr>
              ))}
              {results.length === 0 ? <tr><td colSpan={7} className={styles.muted}>No matches.</td></tr> : null}
            </tbody>
          </table>
        </div>
      ) : null}

      {selected ? (
        <EntityEditor
          key={selected.id || 'new'}
          entity={selected}
          onDone={(msg) => { setNotice(msg); setSelected(null); void search() }}
          onCancel={() => setSelected(null)}
        />
      ) : null}
    </div>
  )
}

function roleText(r: Role): string {
  return [r.role, r.org, r.as_of ? `as of ${r.as_of}` : null].filter(Boolean).join(' · ')
}

function statusTone(status: string): 'ok' | 'warn' | 'bad' | undefined {
  if (status === 'approved') return 'ok'
  if (status === 'ambiguous') return 'warn'
  if (status === 'retired') return 'bad'
  return undefined
}

function EntityEditor({ entity, onDone, onCancel }: {
  entity: Entity
  onDone: (notice: string) => void
  onCancel: () => void
}) {
  const isNew = entity.id === ''
  const [f, setF] = useState({
    kind: entity.kind,
    name_en: entity.name_en ?? '',
    name_zh: entity.name_zh ?? '',
    aliases: entity.aliases.join(', '),
    disambiguation: entity.disambiguation ?? '',
  })
  const [roles, setRoles] = useState<Role[]>(entity.roles.map((r) => ({ ...r })))
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [ok, setOk] = useState<string | null>(null)

  const set = (k: keyof typeof f) =>
    (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) =>
      setF((p) => ({ ...p, [k]: e.target.value }))
  const setRole = (i: number, k: keyof Role) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setRoles((prev) => prev.map((r, j) => (j === i ? { ...r, [k]: e.target.value || null } : r)))

  const cleanRoles = (): Role[] => roles
    .filter((r) => trimmed(r.role))
    .map((r) => ({
      role: trimmed(r.role),
      org: trimmed(r.org) || null,
      as_of: trimmed(r.as_of) || null,
      source_url: trimmed(r.source_url) || null,
    }))

  /** Mirrors the server's rules so the editor sees the problem before a request goes out. */
  const validate = (): string | null => {
    if (!trimmed(f.name_en) && !trimmed(f.name_zh)) return 'An entity needs name_en or name_zh.'
    const list = cleanRoles()
    for (const r of list) {
      if (!r.as_of || !DATE_RE.test(r.as_of)) return `Role "${r.role}" needs as_of as an ISO date (YYYY-MM-DD).`
      if (!r.source_url || !/^https:\/\//i.test(r.source_url)) return `Role "${r.role}" needs an https source_url (evidence for the affiliation).`
    }
    return null
  }

  const payload = () => ({
    kind: trimmed(f.kind),
    name_en: trimmed(f.name_en) || null,
    name_zh: trimmed(f.name_zh) || null,
    aliases: f.aliases.split(',').map((a) => a.trim()).filter(Boolean),
    disambiguation: trimmed(f.disambiguation) || null,
    profile: { roles: cleanRoles() },
  })

  /** One submit path for save and for the status actions: reason first, then the write. */
  const run = async (label: string, act: (reason: string) => Promise<Record<string, unknown>>) => {
    setError(null)
    setOk(null)
    const r = trimmed(reason)
    if (!r) { setError('A reason is required.'); return }
    const problem = validate()
    if (problem) { setError(problem); return }
    setBusy(true)
    try {
      const result = await act(r)
      const same = Array.isArray(result?.same_name) ? (result.same_name as unknown[]).map(String) : []
      setOk(same.length
        ? `${label}. Shares a name with ${same.join(', ')} — resolve it in the disambiguation note.`
        : `${label}.`)
      setReason('')
      onDone(same.length ? `${label} (name shared with ${same.join(', ')})` : label)
    } catch (err) {
      setError(writeError(err))
    } finally {
      setBusy(false)
    }
  }

  const enc = encodeURIComponent(entity.id)
  const save = () => run(isNew ? 'Entity created' : 'Entity saved', (r) =>
    isNew
      ? post('/entities', { reason: r, ...payload() })
      : post(`/entities/${enc}`, { reason: r, ...payload() }, 'PATCH'))
  const approve = () => run('Entity approved', (r) => post(`/entities/${enc}/approve`, { reason: r }))
  const markAmbiguous = () => run('Marked ambiguous', (r) => post(`/entities/${enc}`, { reason: r, status: 'ambiguous' }, 'PATCH'))
  const retire = () => run('Entity retired', (r) => post(`/entities/${enc}/retire`, { reason: r }))

  const hasEvidence = cleanRoles().some((r) => !!r.source_url)

  return (
    <section className={styles.section}>
      <h2 className={styles.sectionH2}>{isNew ? 'New entity' : `Edit ${entity.name_en || entity.name_zh || entity.id} (${entity.id})`}</h2>
      <form className={styles.form} onSubmit={(e) => { e.preventDefault(); void save() }} data-testid="entity-form">
        <div className={styles.grid2}>
          <SelectField id="entity-kind" label="kind" value={f.kind} onChange={set('kind')} options={KINDS} />
          <Field id="entity-name-en" label="name_en" value={f.name_en} onChange={set('name_en')} />
          <Field id="entity-name-zh" label="name_zh (Chinese)" value={f.name_zh} onChange={set('name_zh')} />
          <Field id="entity-aliases" label="aliases (comma list)" value={f.aliases} onChange={set('aliases')} />
        </div>
        <div className={styles.field}>
          <label className={styles.label} htmlFor="entity-disambiguation">disambiguation (what separates this entity from same-name others)</label>
          <textarea
            id="entity-disambiguation"
            data-testid="entity-disambiguation"
            className={styles.textarea}
            value={f.disambiguation}
            onChange={set('disambiguation')}
          />
        </div>

        <div className={styles.label}>Dated roles (each needs an as_of date and an https source)</div>
        {roles.map((r, i) => (
          <div key={i} data-testid={`entity-role-${i}`} style={{ border: '1px solid var(--rule)', borderRadius: 4, padding: 'var(--s2)' }}>
            <div className={styles.grid2}>
              <Field id={`entity-role-role-${i}`} label="role" value={r.role} onChange={setRole(i, 'role')} />
              <Field id={`entity-role-org-${i}`} label="org" value={r.org ?? ''} onChange={setRole(i, 'org')} />
              <Field id={`entity-role-as-of-${i}`} label="as_of (YYYY-MM-DD)" value={r.as_of ?? ''} onChange={setRole(i, 'as_of')} />
              <Field id={`entity-role-url-${i}`} label="source_url (https)" value={r.source_url ?? ''} onChange={setRole(i, 'source_url')} />
            </div>
            <button type="button" className={`${styles.btn} ${styles.btnSm}`} onClick={() => setRoles((p) => p.filter((_, j) => j !== i))} data-testid={`entity-role-drop-${i}`}>
              Remove role
            </button>
          </div>
        ))}
        <button type="button" className={`${styles.btn} ${styles.btnSm}`} onClick={() => setRoles((p) => [...p, { role: '', org: null, as_of: null, source_url: null }])} data-testid="entity-role-add">
          Add role
        </button>

        <div className={styles.field}>
          <label className={styles.label} htmlFor="entity-reason">Reason (required for every write)</label>
          <textarea id="entity-reason" data-testid="entity-reason" className={styles.textarea} value={reason} onChange={(e) => setReason(e.target.value)} />
        </div>

        <Msg error={error} ok={ok} />
        <div className={styles.rowActions}>
          <button type="submit" className={`${styles.btn} ${styles.btnPrimary}`} disabled={busy} data-testid="entity-save">
            {busy ? 'Saving…' : isNew ? 'Create entity' : 'Save changes'}
          </button>
          {!isNew && entity.status !== 'approved' ? (
            <button
              type="button"
              className={`${styles.btn} ${styles.btnPrimary}`}
              disabled={busy || !hasEvidence}
              onClick={() => void approve()}
              data-testid="entity-approve"
              title={hasEvidence ? 'Approve this profile' : 'Approval needs at least one role with an https source_url'}
            >
              Approve
            </button>
          ) : null}
          {!isNew && entity.status !== 'ambiguous' ? (
            <button type="button" className={styles.btn} disabled={busy} onClick={() => void markAmbiguous()} data-testid="entity-ambiguous">
              Mark ambiguous
            </button>
          ) : null}
          {!isNew && entity.status !== 'retired' ? (
            <button type="button" className={`${styles.btn} ${styles.btnDanger}`} disabled={busy} onClick={() => void retire()} data-testid="entity-retire">
              Retire
            </button>
          ) : null}
          <button type="button" className={styles.btn} onClick={onCancel} data-testid="entity-cancel">Cancel</button>
        </div>
        {!isNew && entity.status !== 'approved' && !hasEvidence ? (
          <p className={styles.muted} data-testid="entity-no-evidence">
            Approval is disabled until a role carries an https source: the registry only approves
            what has evidence.
          </p>
        ) : null}
      </form>
    </section>
  )
}
