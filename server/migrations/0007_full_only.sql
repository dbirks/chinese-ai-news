-- D-038 (owner, 2026-12-02): "I want full translations. I don't want to even support summary only."
-- The only rights modes left are `full` (publish the complete, reviewed translation) and
-- `link_only` (the source is off or taken down: nothing of its articles is published). Every row
-- that decided `summary_only` or `excerpt` becomes `link_only` — a takedown, which is the honest
-- mapping, because we no longer publish a summary card or an excerpt of anything.
--
-- publication_snapshots keep their historic rows and public docs as they are: the reconcile sweep
-- (cain/pipeline/reconcile.py) re-evaluates any live snapshot that is not a full translation, and
-- the gate then withdraws it quietly rather than this migration rewriting published history.

UPDATE sources SET rights_mode = 'link_only'
 WHERE rights_mode IN ('summary_only', 'excerpt');

UPDATE article_revisions SET rights_mode = 'link_only'
 WHERE rights_mode IN ('summary_only', 'excerpt');

-- The table CHECK from 0001_init.sql is unnamed in that file, so Postgres named it after the column.
ALTER TABLE sources DROP CONSTRAINT sources_rights_mode_check;
ALTER TABLE sources ADD CONSTRAINT sources_rights_mode_check
  CHECK (rights_mode IN ('link_only','full'));

-- A new source publishes nothing until an editor has checked its terms and raised it to `full`.
ALTER TABLE sources ALTER COLUMN rights_mode SET DEFAULT 'link_only';

COMMENT ON COLUMN sources.rights_mode IS
  'max public mode, D-038: link_only (nothing of the article is published) | full (complete reviewed translation)';
COMMENT ON COLUMN article_revisions.rights_mode IS
  'decision copied from the source at extraction time: link_only | full (D-038 removed summary_only/excerpt)';
COMMENT ON COLUMN publication_snapshots.mode IS
  'the mode this snapshot published under: always full for anything published since D-038; historic rows may still read summary_only/excerpt';
