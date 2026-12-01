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
    assert set(cfg["models"].values()) == {"david-birks/qwen3-8-flash-next", "david-birks/inkling-2-mini",
                                         "david-birks/qwen3-8-27b"}
