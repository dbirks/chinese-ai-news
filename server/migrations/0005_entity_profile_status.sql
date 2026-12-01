-- D-034 (owner polish pass): remember a name we deliberately did *not* profile, so the same useless
-- lookup is not retried on every run.
--   NULL         never asked (the ordinary case: profile_entities will look it up)
--   well_known   a listed/household name: never looked up, never underlined (D-031)
--   not_notable  step 0 said a reader gains nothing from this name — a pseudonymous interviewee, a
--                person named without a surname, a private individual (D-034)
-- An unmatched name (same_entity "no"/"unsure") keeps NULL on purpose: another article may give
-- enough context to identify the person, so that lookup is worth retrying.
ALTER TABLE article_entities ADD COLUMN profile_status text
  CHECK (profile_status IN ('well_known', 'not_notable'));
