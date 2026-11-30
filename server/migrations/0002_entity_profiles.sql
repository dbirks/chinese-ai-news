ALTER TABLE article_entities ADD COLUMN name_en text;

CREATE TABLE entity_lookups (name text NOT NULL, lang text NOT NULL, result jsonb, fetched_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(name, lang));
CREATE UNIQUE INDEX entities_background_url_unique ON entities ((profile->'background'->>'source_url')) WHERE profile->'background'->>'source_url' IS NOT NULL;
