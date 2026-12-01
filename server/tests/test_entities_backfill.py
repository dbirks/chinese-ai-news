"""`cain entities backfill --reprofile` (D-031/D-034): automatic profiles are dropped so names are looked up
again, except a profile that holds a stored Commons photo (entity_photos references it)."""
from __future__ import annotations

from test_api_d033 import add_entity, add_photo
from test_api_public import _doc, add_article, add_source

from cain import db
from cain.cli_ext.entities import backfill


def test_reprofile_drops_auto_profiles_but_keeps_one_with_a_photo(clean_db, capsys):
    add_source()
    add_article("src-exlab", doc=_doc("art_reprofile", {"id": "src-exlab", "name": "Example Lab"}),
                doc_id="art_reprofile", search_text="Sample story for the reprofile test.")
    plain = add_entity("Sample Plain Person", status="auto")
    pictured = add_entity("Sample Pictured Person", status="auto")
    approved = add_entity("Sample Approved Person", status="approved")
    add_photo(pictured)

    backfill(days=365, tag="test-d034", reprofile=True, as_json=True)

    with db.conn() as c:
        left = {r["id"] for r in c.execute("SELECT id FROM entities").fetchall()}
    assert plain not in left
    assert pictured in left
    assert approved in left
    assert '"articles": 1' in capsys.readouterr().out
