// Reader correction reports (ADM-03, READ-01.8): collapsed by default, five categories the
// pipeline can act on, private to operators, rate-limited by the API. We never publish what a
// reader alleges — the form only hands it to an editor.
import {
  useId,
  useMemo,
  useState,
  type FormEvent as ReactFormEvent,
} from 'react'
import type { ArticleView } from '../../api/types'
import {
  CORRECTION_CATEGORIES,
  CORRECTION_CATEGORY_LABELS,
  errorText,
  postCorrection,
  type CorrectionCategory,
} from '../../api/articles'
import { ApiError } from '../../api/client'
import styles from './article.module.css'

type Segment = ArticleView['reading']['segments'][number]

const MESSAGE_MIN = 5
const MESSAGE_MAX = 2000

export const RATE_LIMIT_MESSAGE = 'Too many reports from this browser; try again later.'
export const SUCCESS_MESSAGE = 'Thanks — an editor will look at this.'

type Status = 'idle' | 'sending' | 'sent' | 'failed'

export interface CorrectionFormProps {
  articleId: string
  segments: Segment[]
}

export function CorrectionForm({ articleId, segments }: CorrectionFormProps) {
  const [open, setOpen] = useState(false)
  const [category, setCategory] = useState<CorrectionCategory | ''>('')
  const [segmentId, setSegmentId] = useState('')
  const [message, setMessage] = useState('')
  const [contact, setContact] = useState('')
  const [status, setStatus] = useState<Status>('idle')
  const [formError, setFormError] = useState<string | null>(null)
  const [fieldErrors, setFieldErrors] = useState<{ category?: string; message?: string }>({})

  const uid = useId()
  const categoryFieldId = `${uid}-category`
  const segmentFieldId = `${uid}-segment`
  const messageFieldId = `${uid}-message`
  const contactFieldId = `${uid}-contact`

  // The picker shows the paragraphs the reader can actually see, labelled with their opening text.
  const options = useMemo(
    () =>
      segments
        .filter((segment) => segment.kind !== 'code')
        .map((segment) => {
          const text = (segment.en ?? segment.zh ?? '').trim()
          const preview = text ? `${text.slice(0, 30)}${text.length > 30 ? '…' : ''}` : segment.id
          return { id: segment.id, label: `${segment.id} — ${preview}` }
        }),
    [segments],
  )

  const submit = async (event: ReactFormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const errors: { category?: string; message?: string } = {}
    if (!category) errors.category = 'Pick what the problem is.'
    const trimmed = message.trim()
    if (trimmed.length < MESSAGE_MIN) errors.message = `Say at least ${MESSAGE_MIN} characters.`
    else if (trimmed.length > MESSAGE_MAX) errors.message = `Keep it under ${MESSAGE_MAX} characters (this is ${trimmed.length}).`
    setFieldErrors(errors)
    if (Object.keys(errors).length > 0) {
      setFormError(null)
      return
    }

    setStatus('sending')
    setFormError(null)
    // Validation above guarantees `category` is one of the API's categories.
    const chosen = category as CorrectionCategory
    try {
      await postCorrection({
        target_type: 'article',
        target_id: articleId,
        segment_id: segmentId || null,
        category: chosen,
        message: trimmed,
        contact: contact.trim() || null,
      })
      setStatus('sent')
    } catch (err) {
      setStatus('failed')
      if (err instanceof ApiError && err.status === 429) setFormError(RATE_LIMIT_MESSAGE)
      else if (err instanceof ApiError && err.status === 422) setFormError(errorText(err) ?? 'The report was not accepted.')
      else setFormError('That did not reach us. Try again in a minute.')
    }
  }

  if (!open) {
    return (
      <section className={styles.corrections} data-testid="correction-form">
        <button
          type="button"
          className={styles.reportButton}
          data-testid="correction-open"
          onClick={() => setOpen(true)}
        >
          Report a problem
        </button>
        <p className={styles.reportHint}>
          Mistranslation, a wrong name, missing context — it goes to an editor, not to the public.
        </p>
      </section>
    )
  }

  return (
    <section className={styles.corrections} data-testid="correction-form" aria-labelledby="correction-heading">
      <h2 className={styles.blockHeading} id="correction-heading">
        Report a problem
      </h2>

      {status === 'sent' ? (
        <p className={styles.formDone} role="status" data-testid="correction-done">
          {SUCCESS_MESSAGE}
        </p>
      ) : (
        <form className={styles.form} onSubmit={submit} noValidate>
          <div className={styles.field}>
            <label className={styles.fieldLabel} htmlFor={categoryFieldId}>
              What is wrong?
            </label>
            <select
              id={categoryFieldId}
              className={styles.select}
              data-testid="correction-category"
              value={category}
              aria-invalid={fieldErrors.category ? true : undefined}
              aria-describedby={fieldErrors.category ? `${categoryFieldId}-error` : undefined}
              onChange={(event) => setCategory(event.target.value as CorrectionCategory | '')}
            >
              <option value="">Choose one…</option>
              {CORRECTION_CATEGORIES.map((value) => (
                <option key={value} value={value}>
                  {CORRECTION_CATEGORY_LABELS[value]}
                </option>
              ))}
            </select>
            {fieldErrors.category ? (
              <p className={styles.fieldError} id={`${categoryFieldId}-error`} role="alert">
                {fieldErrors.category}
              </p>
            ) : null}
          </div>

          {options.length > 0 ? (
            <div className={styles.field}>
              <label className={styles.fieldLabel} htmlFor={segmentFieldId}>
                Which paragraph? <span className={styles.optional}>Optional</span>
              </label>
              <select
                id={segmentFieldId}
                className={styles.select}
                data-testid="correction-segment"
                value={segmentId}
                onChange={(event) => setSegmentId(event.target.value)}
              >
                <option value="">Not a specific paragraph</option>
                {options.map((option) => (
                  <option key={option.id} value={option.id}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>
          ) : null}

          <div className={styles.field}>
            <label className={styles.fieldLabel} htmlFor={messageFieldId}>
              What should we know?
            </label>
            <textarea
              id={messageFieldId}
              className={styles.textarea}
              data-testid="correction-message"
              rows={4}
              maxLength={MESSAGE_MAX}
              value={message}
              aria-invalid={fieldErrors.message ? true : undefined}
              aria-describedby={`${messageFieldId}-help${fieldErrors.message ? ` ${messageFieldId}-error` : ''}`}
              onChange={(event) => setMessage(event.target.value)}
            />
            <p className={styles.fieldHelp} id={`${messageFieldId}-help`}>
              {message.trim().length}/{MESSAGE_MAX} characters (at least {MESSAGE_MIN})
            </p>
            {fieldErrors.message ? (
              <p className={styles.fieldError} id={`${messageFieldId}-error`} role="alert">
                {fieldErrors.message}
              </p>
            ) : null}
          </div>

          <div className={styles.field}>
            <label className={styles.fieldLabel} htmlFor={contactFieldId}>
              Email <span className={styles.optional}>Optional</span>
            </label>
            <input
              id={contactFieldId}
              className={styles.input}
              data-testid="correction-contact"
              type="email"
              value={contact}
              aria-describedby={`${contactFieldId}-help`}
              onChange={(event) => setContact(event.target.value)}
            />
            <p className={styles.fieldHelp} id={`${contactFieldId}-help`}>
              Only if you want a reply. We don&apos;t publish it.
            </p>
          </div>

          {formError ? (
            <p className={styles.formError} role="alert" data-testid="correction-error">
              {formError}
            </p>
          ) : null}

          <div className={styles.formRow}>
            <button
              type="submit"
              className={styles.submit}
              data-testid="correction-submit"
              disabled={status === 'sending'}
            >
              {status === 'sending' ? 'Sending…' : 'Send report'}
            </button>
            <button
              type="button"
              className={styles.cancel}
              data-testid="correction-cancel"
              onClick={() => {
                setOpen(false)
                setStatus('idle')
                setFormError(null)
                setFieldErrors({})
              }}
            >
              Cancel
            </button>
          </div>
        </form>
      )}
    </section>
  )
}
