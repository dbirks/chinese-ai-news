-- D-033 (Claude Design prototype): per-article extras, glossary extras, people photos.

-- Model-made additions to one revision, each from its own versioned prompt and run:
--   kind 'title_words' : {"words": [{"zh": "四周年", "pinyin": "sì zhōunián", "en": "fourth anniversary"}, …]}
--                        (pinyin/en null for tokens that are not Chinese words: Latin names, punctuation)
--   kind 'voice_quote' : {"quote": "<verbatim sentence from the English translation>", "author_role": "…"|null}
CREATE TABLE article_extras (
  revision_id text NOT NULL REFERENCES article_revisions(id),
  kind        text NOT NULL,
  data        jsonb NOT NULL,
  run_id      text REFERENCES processing_runs(id),
  created_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (revision_id, kind)
);

-- Model-made additions to one glossary entry:
--   kind 'characters' : {"characters": [{"char": "生", "pinyin": "shēng", "english": "to grow; life",
--                         "words": [{"zh": "学生", "en": "student"}]}], "note": "Together: …"}
CREATE TABLE glossary_extras (
  entry_id   text NOT NULL REFERENCES glossary_entries(id),
  kind       text NOT NULL,
  data       jsonb NOT NULL,
  run_id     text REFERENCES processing_runs(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (entry_id, kind)
);

-- The design's four reader-facing categories (technical|industry|policy|culture); the original seed
-- category stays in category_legacy so the recategorisation can be undone.
ALTER TABLE glossary_entries ADD COLUMN category_legacy text;

-- A person's photo, only from Wikimedia Commons with a reusable licence, stored so readers never fetch it
-- from a third party (PRIV-01). Served by /api/people/{id}/photo.
CREATE TABLE entity_photos (
  entity_id      text PRIMARY KEY REFERENCES entities(id),
  bytes          bytea NOT NULL,
  mime           text NOT NULL,
  width          integer,
  height         integer,
  license        text NOT NULL,       -- e.g. "CC BY-SA 4.0", "CC0", "Public domain"
  credit         text NOT NULL,       -- author/attribution line as Commons states it (plain text)
  file_page_url  text NOT NULL,       -- https://commons.wikimedia.org/wiki/File:…
  fetched_at     timestamptz NOT NULL DEFAULT now()
);
