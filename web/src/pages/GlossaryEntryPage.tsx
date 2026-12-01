// /glossary/:id — D-033 entry: a black band with the headword (124px hanzi, pinyin, first sense,
// category + "seen in" count), the save toggle, the "← Glossary" control and the traditional form;
// then MEANINGS (numbered, examples labelled by origin, VOC-01/02), the model-made CHARACTER BY
// CHARACTER block (hidden entirely when the entry has none), and a rail with WHERE IT APPEARS,
// RELATED WORDS and the reader correction report (VOC-03). Retired/merged ids stay honest (SAVE-05).
import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router'
import { ApiError } from '../api/client'
import { categoryLabel, categorySwatch, exampleKindLabel, getEntry, type GlossaryEntryDetail } from '../api/glossary'
import {
  CORRECTION_CATEGORY_LABELS,
  errorText,
  postCorrection,
  type CorrectionCategory,
} from '../api/articles'
import type { GlossaryEntry } from '../api/types'
import { storyAge } from '../lib/time'
import { isAvailable, useSaved, VOCAB_UNAVAILABLE_MESSAGE } from '../lib/vocab'
import { BookmarkIcon, savePayload } from '../components/annotations/SaveWordButton'
import styles from './GlossaryEntryPage.module.css'

type Result =
  | { attempt: number; id: string; status: 'ok'; entry: GlossaryEntryDetail }
  | { attempt: number; id: string; status: 'missing' }
  | { attempt: number; id: string; status: 'error' }

function EntrySkeleton() {
  return (
    <div className={styles.loading} data-testid="entry-loading" aria-busy="true">
      <span className="visually-hidden">Loading glossary entry…</span>
      <div className={styles.bar} style={{ width: '38%' }} />
      <div className={styles.bar} style={{ width: '72%' }} />
      <div className={styles.bar} style={{ width: '90%' }} />
      <div className={styles.bar} style={{ width: '55%' }} />
    </div>
  )
}

/** The band's save toggle (SAVE-01): accent while unsaved, the prototype's gold once saved. */
function BandSaveButton({ entry }: { entry: GlossaryEntry }) {
  const [saved, toggle, error] = useSaved(entry.id)
  // Probed once per mount: blocked storage must disable the control, not fake a save (AC-18).
  const available = useMemo(() => isAvailable(), [])
  const payload = savePayload(entry, entry.senses[0]?.id ?? null, null)
  return (
    <span className={styles.saveBlock}>
      <button
        type="button"
        className={saved ? styles.saveOn : styles.save}
        aria-pressed={saved}
        disabled={!available}
        onClick={() => toggle(payload)}
        data-testid="save-word"
      >
        <BookmarkIcon saved={saved} className={styles.bookmark} />
        {saved ? 'Saved' : 'Save word'}
      </button>
      {!available || error ? (
        <span className={styles.saveError} role="status" data-testid="save-error">
          {error ?? VOCAB_UNAVAILABLE_MESSAGE}
        </span>
      ) : null}
    </span>
  )
}

/** Categories that make sense for a glossary entry (ADM-03 subset; the API also accepts 'wrong_trend'). */
const TERM_CATEGORIES: CorrectionCategory[] = ['mistranslation', 'wrong_name', 'missing_context', 'other']

/** Entry-scoped correction report (VOC-03): handed to an editor, never rendered publicly. */
function EntryCorrectionForm({ entryId }: { entryId: string }) {
  const [category, setCategory] = useState<CorrectionCategory | ''>('')
  const [message, setMessage] = useState('')
  const [status, setStatus] = useState<'idle' | 'sending' | 'sent' | 'failed'>('idle')
  const [feedback, setFeedback] = useState<string | null>(null)

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const trimmed = message.trim()
    if (!category || trimmed.length < 5) {
      setFeedback('Pick what the problem is and say at least 5 characters.')
      return
    }
    setStatus('sending')
    setFeedback(null)
    try {
      await postCorrection({
        target_type: 'term',
        target_id: entryId,
        category,
        message: trimmed,
      })
      setStatus('sent')
      setMessage('')
      setCategory('')
    } catch (err) {
      setStatus('failed')
      setFeedback(
        err instanceof ApiError && err.status === 429
          ? 'Too many reports from this browser; try again later.'
          : (errorText(err) ?? 'The report could not be sent.'),
      )
    }
  }

  return (
    <details className={styles.corrections} data-testid="entry-correction">
      <summary className={styles.correctionSummary}>Report a problem with this entry</summary>
      {status === 'sent' ? (
        <p className={styles.stateBody} role="status" data-testid="entry-correction-done">
          Thanks — an editor will look at this. The entry changes only after review.
        </p>
      ) : (
        <form className={styles.correctionForm} onSubmit={(e) => void submit(e)}>
          <label className={styles.correctionLabel}>
            What is wrong?
            <select
              className={styles.correctionSelect}
              value={category}
              onChange={(e) => setCategory(e.target.value as CorrectionCategory | '')}
              data-testid="entry-correction-category"
            >
              <option value="">Pick one…</option>
              {TERM_CATEGORIES.map((key) => (
                <option key={key} value={key}>
                  {CORRECTION_CATEGORY_LABELS[key]}
                </option>
              ))}
            </select>
          </label>
          <label className={styles.correctionLabel}>
            What should an editor know?
            <textarea
              className={styles.correctionText}
              value={message}
              rows={3}
              maxLength={2000}
              onChange={(e) => setMessage(e.target.value)}
              data-testid="entry-correction-message"
            />
          </label>
          {feedback ? (
            <p className={styles.correctionError} role="alert" data-testid="entry-correction-error">
              {feedback}
            </p>
          ) : null}
          <button
            type="submit"
            className={styles.retry}
            disabled={status === 'sending'}
            data-testid="entry-correction-send"
          >
            {status === 'sending' ? 'Sending…' : 'Send to editors'}
          </button>
        </form>
      )}
    </details>
  )
}

export function GlossaryEntryPage() {
  const { id = '' } = useParams()
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<Result | null>(null)

  useEffect(() => {
    let alive = true
    getEntry(id)
      .then((entry) => {
        if (alive) setResult({ attempt, id, status: 'ok', entry })
      })
      .catch((err) => {
        if (!alive) return
        const missing = err instanceof ApiError && err.status === 404
        setResult({ attempt, id, status: missing ? 'missing' : 'error' })
      })
    return () => {
      alive = false
    }
  }, [id, attempt])

  const settled = result !== null && result.attempt === attempt && result.id === id ? result : null

  if (!settled) return <EntrySkeleton />

  if (settled.status === 'missing') {
    return (
      <div className={styles.state} data-testid="entry-missing">
        <h1 className={styles.stateTitle}>No glossary entry “{id}”</h1>
        <p className={styles.stateBody}>
          This id has no approved entry, so nothing here is invented to stand in for it.{' '}
          <Link className={styles.link} to="/glossary">
            Browse the glossary
          </Link>
          .
        </p>
      </div>
    )
  }

  if (settled.status === 'error') {
    return (
      <div className={styles.state} data-testid="entry-error" role="alert">
        <h1 className={styles.stateTitle}>This entry couldn&apos;t load</h1>
        <p className={styles.stateBody}>The request failed; the glossary itself is fine. Try again in a minute.</p>
        <p className={styles.stateBody}>
          <button
            type="button"
            className={styles.retry}
            data-testid="entry-retry"
            onClick={() => setAttempt((a) => a + 1)}
          >
            Retry
          </button>
        </p>
      </div>
    )
  }

  const entry = settled.entry
  const retired = entry.status === 'retired'
  // The API follows redirect_to, so an id that differs from the one we asked for means "merged".
  const mergedFrom = entry.id !== id ? id : null
  const traditional = entry.traditional && entry.traditional !== entry.simplified ? entry.traditional : null
  const related = entry.related_articles ?? []
  const relatedTerms = entry.related_terms ?? []
  const chars = entry.characters && entry.characters.characters.length > 0 ? entry.characters : null
  const firstSense = entry.senses[0]?.english ?? null

  return (
    <article className={styles.page} data-testid="glossary-entry" aria-labelledby="entry-heading">
      <header className={styles.band}>
        <div className={styles.bandInner}>
          <Link className={styles.backTop} to="/glossary" data-testid="entry-back">
            ← Glossary
          </Link>
          <div className={styles.bandMain}>
            <h1 className={styles.zh} id="entry-heading" lang="zh-Hans">
              {entry.simplified}
            </h1>
            <div className={styles.bandText}>
              {entry.pinyin ? (
                <span className={styles.pinyin} data-testid="entry-pinyin">
                  {entry.pinyin}
                </span>
              ) : null}
              {firstSense ? <span className={styles.firstSense}>{firstSense}</span> : null}
              <span className={styles.catRow}>
                <span className={styles.swatch} style={{ background: categorySwatch(entry.category) }} aria-hidden="true" />
                <span className={styles.catLabel} data-testid="entry-category">
                  {categoryLabel(entry.category)}
                  {entry.seen_in != null ? ` · seen in ${entry.seen_in} articles` : ''}
                </span>
              </span>
            </div>
          </div>
          <div className={styles.bandControls}>
            <div className={styles.buttonRow}>
              <BandSaveButton entry={entry} />
              <Link className={styles.backDesk} to="/glossary" data-testid="entry-back-desk">
                ← Glossary
              </Link>
            </div>
            {traditional ? (
              <span className={styles.trad} lang="zh-Hant">
                Traditional: {traditional}
              </span>
            ) : null}
          </div>
        </div>
      </header>

      <div className={styles.body}>
        <div className={styles.mainCol}>
          {retired ? (
            <div className={styles.retired} data-testid="entry-retired" role="status">
              <p className={styles.retiredTitle}>This entry was retired.</p>
              {entry.redirect_to ? (
                <p className={styles.retiredBody}>
                  Saved copies of it are kept; the live entry is{' '}
                  <Link className={styles.link} to={`/glossary/${entry.redirect_to}`} data-testid="entry-redirect-link">
                    {entry.redirect_to}
                  </Link>
                  .
                </p>
              ) : (
                <p className={styles.retiredBody}>It is kept only so saved word lists still resolve.</p>
              )}
            </div>
          ) : null}
          {mergedFrom ? (
            <p className={styles.merged} data-testid="entry-merged">
              “{mergedFrom}” was merged into this entry; the old id still resolves (SAVE-05).
            </p>
          ) : null}

          <section className={styles.senses} aria-label="Meanings">
            <h2 className={styles.sectionTitle}>Meanings</h2>
            {entry.senses.length === 0 ? (
              <p className={styles.emptyNote} data-testid="entry-no-senses">
                No approved sense for this entry yet.
              </p>
            ) : (
              <ol className={styles.senseList}>
                {entry.senses.map((sense, index) => (
                  <li className={styles.sense} key={sense.id} data-testid={`entry-sense-${sense.id}`}>
                    <span className={styles.senseNumber} aria-hidden="true">
                      {index + 1}
                    </span>
                    <div className={styles.senseBody}>
                      <p className={styles.senseEnglish}>{sense.english}</p>
                      {sense.note ? <p className={styles.senseNote}>{sense.note}</p> : null}
                      {sense.example_zh || sense.example_en ? (
                        <div className={styles.example}>
                          <p className={styles.exampleKind} data-testid={`entry-example-kind-${sense.id}`}>
                            {exampleKindLabel(sense.example_kind)}
                          </p>
                          {sense.example_zh ? (
                            <p className={styles.exampleZh} lang="zh-Hans">
                              {sense.example_zh}
                            </p>
                          ) : null}
                          {sense.example_en ? <p className={styles.exampleEn}>{sense.example_en}</p> : null}
                        </div>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </section>

          {chars ? (
            <section className={styles.chars} aria-label="Character by character" data-testid="entry-characters">
              <h2 className={styles.sectionTitle}>Character by character</h2>
              <div className={styles.charGrid}>
                {chars.characters.map((c) => (
                  <div className={styles.charBox} key={c.char} data-testid={`entry-char-${c.char}`}>
                    <span className={styles.char} lang="zh-Hans">
                      {c.char}
                    </span>
                    <div className={styles.charText}>
                      {c.pinyin ? <span className={styles.charPinyin}>{c.pinyin}</span> : null}
                      <span className={styles.charEnglish}>{c.english}</span>
                      {c.words.length > 0 ? (
                        <span className={styles.charWords}>
                          {c.words.map((w) => (
                            <span className={styles.charWord} key={`${c.char}-${w.zh}`}>
                              <span className={styles.charWordZh} lang="zh-Hans">
                                {w.zh}
                              </span>
                              <span className={styles.charWordEn}>{w.en}</span>
                            </span>
                          ))}
                        </span>
                      ) : null}
                    </div>
                  </div>
                ))}
              </div>
              {chars.note ? <p className={styles.charNote}>{chars.note}</p> : null}
              <p className={styles.madeBy} data-testid="entry-characters-made-by">
                Written by {chars.made_by}
              </p>
            </section>
          ) : null}
        </div>

        <aside className={styles.rail}>
          <section className={styles.appears} aria-label="Where it appears">
            <h2 className={styles.sectionTitle}>Where it appears</h2>
            {related.length === 0 ? (
              <p className={styles.emptyNote} data-testid="entry-no-related">
                No published article uses this term yet.
              </p>
            ) : (
              <ul className={styles.relatedList} data-testid="entry-related">
                {related.map((story) => (
                  <li className={styles.relatedItem} key={story.id}>
                    <Link className={styles.relatedTitle} to={`/a/${story.id}`}>
                      {story.title_en}
                    </Link>
                    <span className={styles.relatedMeta}>
                      {story.source?.name ?? 'Unknown source'} · {storyAge(story)}
                      {story.forms?.includes('opinion') || story.forms?.includes('interview') ? ' · opinion' : ''}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {relatedTerms.length > 0 ? (
            <section className={styles.relatedWords} aria-label="Related words">
              <h2 className={styles.sectionTitle}>Related words</h2>
              <div className={styles.wordChips}>
                {relatedTerms.map((term) => (
                  <Link
                    key={term.id}
                    to={`/glossary/${term.id}`}
                    className={styles.wordChip}
                    data-testid={`entry-related-term-${term.id}`}
                  >
                    <span className={styles.wordChipZh} lang="zh-Hans">
                      {term.simplified}
                    </span>
                    <span className={styles.wordChipEn}>{term.senses[0]?.english ?? ''}</span>
                  </Link>
                ))}
              </div>
            </section>
          ) : null}

          <EntryCorrectionForm entryId={entry.id} />
        </aside>
      </div>
    </article>
  )
}
