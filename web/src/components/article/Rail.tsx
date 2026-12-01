// The right rail (D-033): who wrote it, which glossary words the piece annotates, and — under the
// body on phones — nothing else. Every block here is built from fields the record carries; an
// absent author intro leaves the bio out rather than filling it in.
import { bylineName } from '../../lib/byline'
import { Link } from 'react-router'
import type { Annotation, ArticleView, GlossaryEntry } from '../../api/types'
import { isAvailable, VOCAB_UNAVAILABLE_MESSAGE } from '../../lib/vocab'
import { modelName } from '../../lib/models'
import { SaveWordButton } from '../annotations/SaveWordButton'
import { pickUsedSenseId } from '../annotations/ContextCard'
import styles from './article.module.css'

/**
 * Reader-facing source label: `Wikipedia` for a Wikipedia page, else the bare hostname (D-031).
 * Two sources on one host are told apart by their titles, not by a duplicated host name.
 */
function sourceLabel(url: string, title: string, all: { title: string; url: string }[], index: number): string {
  let host = ''
  try {
    const hostname = new URL(url).hostname.toLowerCase()
    host = hostname === 'wikipedia.org' || hostname.endsWith('.wikipedia.org') ? 'Wikipedia' : hostname.replace(/^www\./, '')
  } catch {
    return title.trim() || url
  }
  const sameHost = all.filter((src) => sourceHost(src.url) === sourceHost(url))
  if (sameHost.length > 1) return title.trim() || host
  void index
  return host
}

function sourceHost(url: string): string {
  try {
    const hostname = new URL(url).hostname.toLowerCase()
    return hostname === 'wikipedia.org' || hostname.endsWith('.wikipedia.org') ? 'wikipedia.org' : hostname
  } catch {
    return url
  }
}

export interface AuthorBoxProps {
  article: Pick<ArticleView, 'author' | 'author_profile'>
}

/**
 * "About the author". With an `author_profile` the intro and its sources come from there; without
 * one the box is the name alone — no invented biography.
 */
export function AuthorBox({ article }: AuthorBoxProps) {
  const profile = article.author_profile ?? null
  const name = bylineName(article.author) ?? profile?.name_en ?? profile?.name_zh ?? null
  if (!name && !profile) return null

  const summary = profile?.background ?? null
  const background = summary && summary.text_en.trim() ? summary : null
  const sources = background
    ? (background.sources && background.sources.length > 0
        ? background.sources
        : [{ title: background.source_title, url: background.source_url }]
      ).slice(0, 3)
    : []

  return (
    <section className={styles.authorBox} data-testid="author-box" aria-labelledby="author-heading">
      <h2 className={styles.authorLabel} id="author-heading">
        About the author
      </h2>
      <p className={styles.authorName} data-testid="author-name">
        {name}
      </p>

      {background ? (
        <p className={styles.authorBio} data-testid="author-bio">
          {background.text_en}
        </p>
      ) : (
        <p className={styles.authorNone}>We have no background on this author yet.</p>
      )}

      {sources.length > 0 ? (
        <p className={styles.authorSources} data-testid="author-sources">
          {'Sources: '}
          {sources.map((src, index) => (
            <span key={`${src.url}-${index}`}>
              {index > 0 ? ' · ' : ''}
              <a className={styles.authorLink} href={src.url} target="_blank" rel="noopener noreferrer">
                {`${sourceLabel(src.url, src.title, sources, index)} ↗`}
              </a>
            </span>
          ))}
        </p>
      ) : null}

      {background?.summarized_by ? (
        <p className={styles.authorMeta} data-testid="author-attribution">
          {`Intro researched from the sources above and written by ${
            modelName(background.summarized_by) ?? 'our pipeline'
          }.`}
        </p>
      ) : null}

      {profile?.id ? (
        <Link className={styles.authorProfile} to={`/people/${profile.id}`} data-testid="author-profile-link">
          Profile <span aria-hidden="true">→</span>
        </Link>
      ) : null}
    </section>
  )
}

/** The glossary entries this article annotates, once each, in reading order. */
export function articleWords(annotations: Annotation[]): { entry: GlossaryEntry; senseId: string | null }[] {
  const seen = new Set<string>()
  const words: { entry: GlossaryEntry; senseId: string | null }[] = []
  for (const ann of annotations) {
    const entry = ann.glossary
    if (!entry || seen.has(entry.id)) continue
    seen.add(entry.id)
    words.push({ entry, senseId: pickUsedSenseId(entry, (ann as { sense_id?: string | null }).sense_id) })
  }
  return words
}

function WordRow({ entry, senseId, articleId }: { entry: GlossaryEntry; senseId: string | null; articleId: string }) {
  const sense = entry.senses.find((s) => s.id === senseId) ?? entry.senses[0] ?? null

  return (
    <li className={styles.wordRow} data-testid={`word-row-${entry.id}`}>
      <Link className={styles.wordZh} to={`/glossary/${entry.id}`} lang="zh-Hans" data-testid={`word-link-${entry.id}`}>
        {entry.simplified}
      </Link>
      <Link className={styles.wordSense} to={`/glossary/${entry.id}`}>
        <span className={styles.wordPinyin}>{entry.pinyin}</span>
        {entry.pinyin ? ' · ' : ''}
        {sense?.english ?? 'no English sense yet'}
      </Link>
      {/* The same bookmark control the term card uses, so one word never disagrees with another (SAVE-01). */}
      <span className={styles.wordSave} data-testid={`word-save-${entry.id}`}>
        <SaveWordButton
          entry={entry}
          senseId={sense?.id ?? null}
          articleId={articleId}
          english={sense?.english ?? ''}
          variant="icon"
        />
      </span>
    </li>
  )
}

export interface WordsInArticleProps {
  annotations: Annotation[]
  articleId: string
}

export function WordsInArticle({ annotations, articleId }: WordsInArticleProps) {
  const words = articleWords(annotations)
  // One honest limitation for the whole block instead of a note on every row (AC-18).
  const blocked = words.length > 0 && !isAvailable()
  return (
    <section className={styles.words} data-testid="words-in-article" aria-labelledby="words-heading">
      <h2 className={styles.railLabel} id="words-heading">
        Words in this article
      </h2>
      {words.length === 0 ? (
        <p className={styles.wordsEmpty} data-testid="words-empty">
          No glossary words are marked in this piece yet.
        </p>
      ) : (
        <>
          <ul className={styles.wordList}>
            {words.map((word) => (
              <WordRow key={word.entry.id} entry={word.entry} senseId={word.senseId} articleId={articleId} />
            ))}
          </ul>
          {blocked ? (
            <p className={styles.wordsBlocked} role="status" data-testid="words-blocked">
              {VOCAB_UNAVAILABLE_MESSAGE}
            </p>
          ) : null}
        </>
      )}
    </section>
  )
}
