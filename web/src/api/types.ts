// Mirrors server/src/cain/api/schemas.py (contract: docs/ARCHITECTURE.md §8).
// Will be cross-checked against the generated schema (pnpm gen:api).
// D-038: the site publishes full translations only, so a public story is either `full` or not
// published at all (`link_only`, source off). There is no summary/excerpt mode any more.
export type Mode = 'link_only' | 'full'
export type SectionKey = 'models_research' | 'voices' | 'open_source' | 'industry_society'
export interface SourceRef { id: string; name: string; name_zh: string | null; source_type: string; homepage: string }
export interface StoryCard {
  id: string; title_en: string; title_zh: string | null; source: SourceRef; author: string | null
  forms: string[]; section: SectionKey | null; topics: string[]
  published_at: string | null; discovered_at: string; is_archival: boolean
  teaser: string[]            // first 1–3 TL;DR bullets (empty for link_only)
  mode: Mode; original_url: string; why_selected: string | null; score: number | null
  /** D-036 front-page lead inputs (screen v3 lead_appeal 0–1; source text length in characters). */
  lead_appeal?: number | null; body_chars?: number | null
  dither_seed: number         // deterministic per article, for the dither art
  /** D-033 Voices cards: a sentence copied verbatim from the translation, and the author's role as the article
   *  states it. Absent/null until the pipeline has made them. */
  pull_quote?: string | null; author_role?: string | null
}
export interface TrendItem { id: string; cluster_id: string | null; rank: number; kind: 'event'|'topic'|'discussion'; label: 'emerging'|'established'|'renewed_discussion'|'single_source'
  confirmation: string; title_en: string; title_zh: string | null; synthesis: string | null
  independent_sources: number; total_mentions: number; first_seen_at: string | null; last_seen_at: string | null
  articles: { id: string; title_en: string; source: string; published_at: string | null }[] }
export interface TrendBlock { calculated_at: string | null; window_hours: number; stale: boolean; status: 'ok'|'empty'|'stale'|'never'; items: TrendItem[] }
export interface FeaturedWord { day: string; entry: GlossaryEntry; article: { id: string; title_en: string } | null; reason: string }
export interface HomeResponse { generated_at: string; top_pick: StoryCard | null; trending: TrendBlock
  sections: { key: SectionKey; name: string; items: StoryCard[] }[]; featured_word: FeaturedWord | null
  pipeline: { last_poll_at: string | null; stale: boolean } }
export interface Page<T> { items: T[]; next_cursor: string | null }
export interface GlossaryEntry { id: string; simplified: string; traditional: string | null; pinyin: string; category: string
  senses: { id: string; english: string; note: string | null; example_zh: string | null; example_en: string | null; example_kind: string | null }[]
  status: 'approved'|'retired'; redirect_to: string | null
  /** D-033: current published articles that annotate this entry (glossary list/entry endpoints only). */
  seen_in?: number | null }
export interface Annotation { id: string; sense_id: string | null; segment_id: string; layer: 'en'|'zh'|'summary'; start: number; end: number; surface: string
  kind: 'term'|'vocab'|'cultural'|'person'|'organization'|'contested'; learning_only: boolean; uncertain: boolean
  note: string | null; glossary: GlossaryEntry | null; entity: EntityCard | null }
export interface EntityCard { id: string | null; kind: string; name_en: string | null; name_zh: string | null
  /** D-034: tone-marked pinyin of name_zh (absent on older docs). */
  name_pinyin?: string | null
  context_note: string | null; roles: { role: string; org: string | null; as_of: string | null; source_url: string | null }[]; status: string
  /** English summary of the entity's Wikipedia article (null/absent until the pipeline has one). */
  background?: { text_en: string; source_title: string; source_url: string; source_lang: 'zh' | 'en' | 'web'; summarized_by: string; sources?: { title: string; url: string }[] } | null }
export interface RunInfo { stage: string; provider: string; requested_model: string; resolved_model: string | null
  started_at: string; completed_at: string | null; prompt_id: string | null }
export interface ReviewInfo { result: string; reviewer_kind: 'model'|'human'; reviewer: string; independent: boolean; scope: string
  completed_at: string; minor_findings: number }
export interface Provenance { summary: { version: number; run: RunInfo; review: ReviewInfo | null } | null
  translation: { version: number; source_revision: number; scope: string; run: RunInfo; review: ReviewInfo | null; status: string } | null
  source_published_at: string | null; discovered_at: string; last_updated_at: string }
export interface ArticleView extends StoryCard {
  tldr: { input_scope: string; claims: { text: string; claim_type: string; speaker: string | null; segment_ids: string[] }[]; thesis: string | null; caveats: string[] } | null
  reading: { mode: Mode; reason: string; segments: { id: string; kind: string; zh: string | null; en: string | null }[] }
  annotations: Annotation[]; entities: EntityCard[]; provenance: Provenance
  corrections: { public_note: string; at: string }[]; related: StoryCard[]
  /** D-033: the Chinese title split into words (pinyin/en null for Latin names and punctuation). */
  title_gloss?: TitleGloss | null
  /** D-033: the author, with a web-sourced intro (background) when one passed the context check. */
  author_profile?: EntityCard | null }
export interface TitleWord { zh: string; pinyin: string | null; en: string | null }
export interface TitleGloss { words: TitleWord[]; made_by: string }
/** D-033 glossary categories shown to readers (older entries may still carry a legacy value until recategorised). */
export type GlossaryCategory = 'technical' | 'industry' | 'policy' | 'culture'
export interface GlossaryCharacter { char: string; pinyin: string; english: string; words: { zh: string; en: string }[] }
export interface GlossaryCharacters { characters: GlossaryCharacter[]; note: string | null; made_by: string }
export interface PersonPhoto { url: string; license: string; credit: string; file_page_url: string }
export interface PersonHit { id: string; name_en: string | null; name_zh: string | null; role: string | null }
export interface FeedCounts { week_total: number; by_section: Record<string, number>; by_form: Record<string, number> }
