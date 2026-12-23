-- Fast story lists. public_doc averages ~33 KB (the reading text, annotations, related, entities),
-- is TOASTed, and every `public_doc->>'…'` in a list query detoasted the whole document for every
-- snapshot row, superseded ones included: one home column read ~600 MB and /api/home took ~20 s.
--
-- `card` is public_doc without its heavy article-page keys: everything a StoryCard / SearchHit needs
-- (~1-2 KB, kept inline). It is generated from public_doc, so it is never written separately and can
-- never disagree with it; list queries filter, sort and project from `card` and only the article
-- page reads public_doc. Same allowlisted projection (API-01), just fewer keys.
ALTER TABLE publication_snapshots
  ADD COLUMN card jsonb GENERATED ALWAYS AS (
    public_doc - ARRAY['reading', 'annotations', 'related', 'entities', 'tldr', 'provenance',
                       'title_gloss', 'author_profile', 'corrections']
  ) STORED;

COMMENT ON COLUMN publication_snapshots.card IS
  'public_doc minus the article-page-only keys; what list queries read (StoryCard fields).';
