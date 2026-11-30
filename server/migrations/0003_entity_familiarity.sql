-- D-031: a name most US readers already know (OpenAI, Anthropic…) is not underlined in that article.
ALTER TABLE article_entities ADD COLUMN well_known boolean NOT NULL DEFAULT false;
