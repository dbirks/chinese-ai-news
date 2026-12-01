-- D-034 (trend themes): a trend is a *theme developing across different stories*, which the
-- `trend_themes` model pass finds over a window's published articles. Such an item groups articles
-- by the theme the model named, not by one shared event or entity, so it has **no** event cluster:
--   cluster_id IS NULL  → a theme item (kind 'topic', ranked in model order, no I/B/M/F/E components)
--   cluster_id NOT NULL → an event/topic cluster from trends/cluster.py (unchanged)
-- The public API already tolerates the empty side (feeds.py LEFT JOINs event_clusters and prints
-- "unknown" when there is no cluster to read a confirmation from).
ALTER TABLE trend_items ALTER COLUMN cluster_id DROP NOT NULL;

COMMENT ON COLUMN trend_items.cluster_id IS
  'event_clusters id for cluster-derived items; NULL for a D-034 theme item (trend_themes pass)';
