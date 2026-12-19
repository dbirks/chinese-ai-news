def test_migrations_applied(clean_db):
    from cain import db

    with db.conn() as c:
        n = c.execute("SELECT count(*) AS n FROM schema_migrations").fetchone()["n"]
    assert n >= 1


def test_ids_unique():
    from cain.ids import new_id

    ids = {new_id("art") for _ in range(1000)}
    assert len(ids) == 1000 and all(i.startswith("art_") for i in ids)


def test_pipeline_config_loads():
    from cain.config import pipeline_config

    cfg = pipeline_config()
    from cain.cli import ALLOWED_MODEL_IDS

    # Every alias must point at an owner-approved Collective model id (the ids change as models come and go).
    assert set(cfg["models"].values()) <= ALLOWED_MODEL_IDS
    assert cfg["models"]["flash"] != cfg["models"]["qwen27"]  # reviewer stays a different model
