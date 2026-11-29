// Glossary admin (ADM): search (public /api/glossary), edit an entry + its senses, retire with an
// optional redirect, and set a day's featured word. Writes are reason-gated POST/PATCH /api/admin.
import { useState } from 'react'
import { adminFetch, errorMessage } from './api'
import { PageTitle, Msg, Mono, Badge, ReasonForm, Field, SelectField } from './adminShared'
import styles from './admin.module.css'

interface Sense { id?: string; english: string; note?: string | null; example_zh?: string | null; example_en?: string | null; example_kind?: string | null; example_source_url?: string | null }
interface Entry { id: string; simplified: string; traditional: string | null; pinyin: string; category: string; status: string; redirect_to: string | null; senses: Sense[] }
interface Page_ { items: Entry[]; next_cursor: string | null }

const CATEGORIES = ['vocab', 'technical', 'cultural', 'idiom']
const EXAMPLE_KINDS = ['', 'generated_example', 'sourced_quote']

export function Glossary() {
  const [q, setQ] = useState('')
  const [results, setResults] = useState<Entry[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<Entry | null>(null)

  const search = async () => {
    setError(null)
    try {
      const res = await fetch(`/api/glossary?q=${encodeURIComponent(q)}&limit=30`, { headers: { accept: 'application/json' } })
      if (!res.ok) throw new Error(`Search failed (${res.status})`)
      const page = await res.json() as Page_
      setResults(page.items)
      setSelected(null)
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  return (
    <div>
      <PageTitle>Glossary</PageTitle>
      <Msg error={error} />

      <div className={styles.toolbar}>
        <div className={styles.field}>
          <label className={styles.label} htmlFor="gls-q">Search</label>
          <input id="gls-q" data-testid="glossary-search" className={styles.input} value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); void search() } }} />
        </div>
        <button type="button" className={styles.btn} onClick={() => void search()} data-testid="glossary-search-btn">Search</button>
        <button type="button" className={styles.btn} onClick={() => { setSelected({ id: '', simplified: '', pinyin: '', traditional: null, category: 'vocab', status: 'approved', redirect_to: null, senses: [{ english: '' }] }) }} data-testid="glossary-new">New entry</button>
      </div>

      {results ? (
        <div className={styles.tableWrap}>
          <table className={styles.table} data-testid="glossary-results">
            <thead><tr><th>id</th><th>simplified</th><th>pinyin</th><th>category</th><th>status</th><th></th></tr></thead>
            <tbody>
              {results.map((e) => (
                <tr key={e.id}>
                  <td><Mono>{e.id}</Mono></td>
                  <td>{e.simplified} <span className={styles.muted}>{e.traditional ?? ''}</span></td>
                  <td className={styles.mono}>{e.pinyin}</td>
                  <td><Mono>{e.category}</Mono></td>
                  <td><Badge tone={e.status === 'approved' ? 'ok' : e.status === 'retired' ? undefined : 'warn'}>{e.status}</Badge></td>
                  <td><button type="button" className={`${styles.btn} ${styles.btnSm}`} onClick={() => setSelected(e)} data-testid={`edit-${e.id}`}>Edit</button></td>
                </tr>
              ))}
              {results.length === 0 ? <tr><td colSpan={6} className={styles.muted}>No matches.</td></tr> : null}
            </tbody>
          </table>
        </div>
      ) : null}

      {selected ? <EntryEditor entry={selected} onDone={() => setSelected(null)} /> : null}
      <FeatureForm />
    </div>
  )
}

function EntryEditor({ entry, onDone }: { entry: Entry; onDone: () => void }) {
  const isNew = entry.id === ''
  const [f, setF] = useState({ simplified: entry.simplified, pinyin: entry.pinyin, traditional: entry.traditional ?? '', category: entry.category, status: entry.status })
  const [senses, setSenses] = useState<Sense[]>(entry.senses.length ? entry.senses : [{ english: '' }])
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setF((p) => ({ ...p, [k]: e.target.value }))
  const setSense = (i: number, k: keyof Sense) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setSenses((prev) => prev.map((s, j) => (j === i ? { ...s, [k]: e.target.value } : s)))

  return (
    <section className={styles.section}>
      <h2 className={styles.sectionH2}>{isNew ? 'New glossary entry' : `Edit ${entry.simplified} (${entry.id})`}</h2>
      <EntryForm
        testid={isNew ? 'glossary-create' : `glossary-edit-${entry.id}`}
        method={isNew ? 'POST' : 'PATCH'}
        path={isNew ? '/glossary' : `/glossary/${encodeURIComponent(entry.id)}`}
        f={f} set={set} senses={senses} setSense={setSense}
        addSense={() => setSenses((p) => [...p, { english: '' }])}
        dropSense={(i) => setSenses((p) => p.filter((_, j) => j !== i))}
        onDone={onDone}
      />
      {!isNew ? <RetireForm entry={entry} onDone={onDone} /> : null}
    </section>
  )
}

function RetireForm({ entry, onDone }: { entry: Entry; onDone: () => void }) {
  const [redirect, setRedirect] = useState('')
  return (
    <ReasonForm
      testid={`glossary-retire-${entry.id}`}
      label="Retire entry (optional redirect entry id)"
      path={`/glossary/${encodeURIComponent(entry.id)}/retire`}
      danger
      submitLabel="Retire"
      buildBody={() => (redirect.trim() ? { redirect_to: redirect.trim() } : {})}
      onDone={onDone}
      fields={<Field id={`retire-redirect-${entry.id}`} label="redirect_to (optional, gls_…)" value={redirect} onChange={(e) => setRedirect(e.target.value)} />}
    />
  )
}

function EntryForm({ testid, method, path, f, set, senses, setSense, addSense, dropSense, onDone }: {
  testid: string; method: 'POST' | 'PATCH'; path: string; f: { simplified: string; pinyin: string; traditional: string; category: string; status: string }
  set: (k: 'simplified' | 'pinyin' | 'traditional' | 'category' | 'status') => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => void
  senses: Sense[]; setSense: (i: number, k: keyof Sense) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => void
  addSense: () => void; dropSense: (i: number) => void; onDone: () => void
}) {
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [ok, setOk] = useState<string | null>(null)

  const submit = async () => {
    setError(null); setOk(null)
    const r = reason.trim()
    if (!r) { setError('A reason is required.'); return }
    if (!f.simplified.trim() || !f.pinyin.trim()) { setError('simplified and pinyin are required.'); return }
    const cleanSenses = senses.filter((s) => s.english.trim()).map((s) => ({
      english: s.english.trim(),
      ...(s.note ? { note: s.note } : {}),
      ...(s.example_zh ? { example_zh: s.example_zh } : {}),
      ...(s.example_en ? { example_en: s.example_en } : {}),
      ...(s.example_kind ? { example_kind: s.example_kind } : {}),
      ...(s.example_source_url ? { example_source_url: s.example_source_url } : {}),
    }))
    if (cleanSenses.length === 0) { setError('At least one sense with English text is required.'); return }
    setBusy(true)
    try {
      await adminFetch(path, { method, body: { reason: r, simplified: f.simplified.trim(), pinyin: f.pinyin.trim(), traditional: f.traditional.trim() || null, category: f.category, status: f.status, senses: cleanSenses } })
      setOk('Saved.')
      setReason('')
      onDone()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className={styles.form} onSubmit={(e) => { e.preventDefault(); void submit() }} data-testid={testid}>
      <div className={styles.grid2}>
        <Field id={`${testid}-simplified`} label="simplified" value={f.simplified} onChange={set('simplified')} />
        <Field id={`${testid}-pinyin`} label="pinyin (tone marks)" value={f.pinyin} onChange={set('pinyin')} />
        <Field id={`${testid}-traditional`} label="traditional (optional)" value={f.traditional} onChange={set('traditional')} />
        <SelectField id={`${testid}-category`} label="category" value={f.category} onChange={set('category')} options={CATEGORIES} />
        <SelectField id={`${testid}-status`} label="status" value={f.status} onChange={set('status')} options={['candidate', 'approved', 'retired']} />
      </div>
      <div className={styles.label}>Senses</div>
      {senses.map((s, i) => (
        <div key={i} style={{ border: '1px solid var(--rule)', borderRadius: 4, padding: 'var(--s2)' }}>
          <div className={styles.field}>
            <label className={styles.label}>English (required)</label>
            <input className={styles.input} data-testid={`${testid}-sense-en-${i}`} value={s.english} onChange={setSense(i, 'english')} />
          </div>
          <div className={styles.grid2}>
            <Field id={`${testid}-sense-note-${i}`} label="note" value={s.note ?? ''} onChange={setSense(i, 'note')} />
            <Field id={`${testid}-sense-zh-${i}`} label="example_zh" value={s.example_zh ?? ''} onChange={setSense(i, 'example_zh')} />
            <Field id={`${testid}-sense-en-${i}`} label="example_en" value={s.example_en ?? ''} onChange={setSense(i, 'example_en')} />
            <SelectField id={`${testid}-sense-kind-${i}`} label="example_kind" value={s.example_kind ?? ''} onChange={setSense(i, 'example_kind')} options={EXAMPLE_KINDS} />
          </div>
          <button type="button" className={`${styles.btn} ${styles.btnSm}`} onClick={() => dropSense(i)} data-testid={`${testid}-drop-sense-${i}`}>Remove sense</button>
        </div>
      ))}
      <button type="button" className={`${styles.btn} ${styles.btnSm}`} onClick={addSense} data-testid={`${testid}-add-sense`}>Add sense</button>
      <div className={styles.field}>
        <label className={styles.label} htmlFor={`${testid}-reason`}>Reason (required)</label>
        <textarea id={`${testid}-reason`} data-testid={`${testid}-reason`} className={styles.textarea} value={reason} onChange={(e) => setReason(e.target.value)} />
      </div>
      <Msg error={error} ok={ok} />
      <button type="submit" className={`${styles.btn} ${styles.btnPrimary}`} disabled={busy} data-testid={`${testid}-submit`}>{busy ? 'Saving…' : 'Save entry'}</button>
    </form>
  )
}

function FeatureForm() {
  const [day, setDay] = useState(() => new Date().toISOString().slice(0, 10))
  const [entryId, setEntryId] = useState('')
  return (
    <section className={styles.section}>
      <h2 className={styles.sectionH2}>Featured word of a day</h2>
      <ReasonForm
        testid="feature-word"
        label="Set the featured word for a day"
        path="/featured-word"
        submitLabel="Set featured word"
        buildBody={() => ({ day: day.trim(), entry_id: entryId.trim() })}
        fields={
          <div className={styles.grid2}>
            <Field id="feat-day" label="day (YYYY-MM-DD)" value={day} onChange={(e) => setDay(e.target.value)} />
            <Field id="feat-entry" label="entry id (gls_…)" value={entryId} onChange={(e) => setEntryId(e.target.value)} />
          </div>
        }
      />
    </section>
  )
}
