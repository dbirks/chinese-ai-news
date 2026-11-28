"""Glossary entry lookup, search, API shaping, and longest-match text scanning."""
from __future__ import annotations

import base64
import binascii
import json
import threading
import time
from typing import Any

from cain import db
from cain.config import settings
from cain.glossary import pinyin as pinyin_utils

_MAX_REDIRECT_HOPS = 5
_TRIE_TTL_S = 300.0
_END = ""

_trie_lock = threading.Lock()
_trie_cache: dict[str, Any] = {
    "trie": None,
    "expires_at": 0.0,
    "db_url": None,
}


def as_api(entry_row_with_senses: dict[str, Any]) -> dict[str, Any]:
    """Shape a glossary entry row + senses list into ARCHITECTURE §8 GlossaryEntry."""
    return {
        "id": entry_row_with_senses["id"],
        "simplified": entry_row_with_senses["simplified"],
        "traditional": entry_row_with_senses.get("traditional"),
        "pinyin": entry_row_with_senses["pinyin"],
        "category": entry_row_with_senses["category"],
        "senses": [
            {
                "id": s["id"],
                "english": s["english"],
                "note": s.get("note"),
                "example_zh": s.get("example_zh"),
                "example_en": s.get("example_en"),
                "example_kind": s.get("example_kind"),
            }
            for s in entry_row_with_senses.get("senses", [])
        ],
        "status": entry_row_with_senses["status"],
        "redirect_to": entry_row_with_senses.get("redirect_to"),
    }


def _fetch_senses_map(c: Any, entry_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    if not entry_ids:
        return {}
    rows = c.execute(
        """
        SELECT entry_id, id, english, note, example_zh, example_en, example_kind
        FROM glossary_senses
        WHERE entry_id = ANY(%s)
        ORDER BY entry_id, ordinal ASC
        """,
        (entry_ids,),
    ).fetchall()
    grouped: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        grouped.setdefault(r["entry_id"], []).append(r)
    return grouped


def get_entry(entry_id: str) -> dict[str, Any] | None:
    """Fetch a glossary entry by ID, following redirect_to up to 5 hops (retired entries still resolve)."""
    visited: set[str] = set()
    cur_id = entry_id
    row: dict[str, Any] | None = None

    with db.conn() as c:
        for hop in range(_MAX_REDIRECT_HOPS + 1):
            if cur_id in visited:
                break
            visited.add(cur_id)
            fetched = c.execute(
                """
                SELECT id, simplified, traditional, pinyin, category, status, redirect_to
                FROM glossary_entries
                WHERE id = %s
                """,
                (cur_id,),
            ).fetchone()
            if fetched is None:
                break
            row = fetched
            nxt = row.get("redirect_to")
            if not nxt or hop == _MAX_REDIRECT_HOPS:
                break
            cur_id = nxt

        if row is None:
            return None

        senses = c.execute(
            """
            SELECT id, english, note, example_zh, example_en, example_kind
            FROM glossary_senses
            WHERE entry_id = %s
            ORDER BY ordinal ASC
            """,
            (row["id"],),
        ).fetchall()

    return as_api({**row, "senses": senses})


def _encode_cursor(offset: int) -> str:
    payload = json.dumps({"offset": offset}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii")


def _decode_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        offset = int(data["offset"])
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise ValueError("Invalid search cursor") from exc
    if offset < 0:
        raise ValueError("Invalid search cursor offset")
    return offset


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search(
    q: str = "",
    category: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> tuple[list[dict[str, Any]], str | None]:
    """Search non-candidate glossary entries by Chinese, pinyin prefix, or English sense."""
    limit = max(1, min(int(limit), 200))
    offset = _decode_cursor(cursor)
    q_clean = (q or "").strip()

    where_clauses: list[str] = ["e.status <> 'candidate'"]
    where_params: list[Any] = []

    if category:
        where_clauses.append("e.category = %s")
        where_params.append(category)

    if q_clean:
        q_like = f"%{_escape_like(q_clean)}%"
        q_plain = pinyin_utils.plain(q_clean)

        match_parts = [
            "e.simplified ILIKE %s ESCAPE '\\'",
            "COALESCE(e.traditional, '') ILIKE %s ESCAPE '\\'",
            "EXISTS (SELECT 1 FROM glossary_senses s WHERE s.entry_id = e.id AND s.english ILIKE %s ESCAPE '\\')",
        ]
        match_params: list[Any] = [q_like, q_like, q_like]
        if q_plain:
            match_parts.append("e.pinyin_plain LIKE %s ESCAPE '\\'")
            match_params.append(f"{_escape_like(q_plain)}%")

        where_clauses.append("(" + " OR ".join(match_parts) + ")")
        where_params.extend(match_params)

        exact_parts = [
            "e.simplified = %s",
            "e.traditional = %s",
            "EXISTS (SELECT 1 FROM glossary_senses s WHERE s.entry_id = e.id AND lower(s.english) = lower(%s))",
        ]
        exact_params: list[Any] = [q_clean, q_clean, q_clean]
        if q_plain:
            exact_parts.append("e.pinyin_plain = %s")
            exact_params.append(q_plain)

        order_expr = (
            f"CASE WHEN ({' OR '.join(exact_parts)}) THEN 0 ELSE 1 END ASC, "
            "char_length(e.simplified) ASC, e.simplified ASC, e.id ASC"
        )
        select_params = [*where_params, *exact_params, limit + 1, offset]
        # Wait: exact_params appear in ORDER BY, which comes AFTER WHERE!
        # Let's keep WHERE params first, then ORDER BY params, then LIMIT/OFFSET.
    else:
        order_expr = "char_length(e.simplified) ASC, e.simplified ASC, e.id ASC"
        select_params = [*where_params, limit + 1, offset]

    sql = f"""
        SELECT e.id, e.simplified, e.traditional, e.pinyin, e.category, e.status, e.redirect_to
        FROM glossary_entries e
        WHERE {' AND '.join(where_clauses)}
        ORDER BY {order_expr}
        LIMIT %s OFFSET %s
    """

    with db.conn() as c:
        rows = c.execute(sql, select_params).fetchall()
        has_more = len(rows) > limit
        page_rows = rows[:limit]
        senses_map = _fetch_senses_map(c, [r["id"] for r in page_rows])

    items = [as_api({**r, "senses": senses_map.get(r["id"], [])}) for r in page_rows]
    next_cursor = _encode_cursor(offset + limit) if has_more else None
    return items, next_cursor


def invalidate_cache() -> None:
    """Clear the cached term trie (e.g., after glossary seed updates)."""
    with _trie_lock:
        _trie_cache["trie"] = None
        _trie_cache["expires_at"] = 0.0
        _trie_cache["db_url"] = None


def _insert_term(trie: dict[str, Any], term: str, entry_id: str) -> None:
    node = trie
    for ch in term:
        child = node.get(ch)
        if child is None:
            child = {}
            node[ch] = child
        node = child
    node.setdefault(_END, entry_id)


def _get_trie() -> dict[str, Any]:
    now = time.monotonic()
    cur_url = settings().database_url
    with _trie_lock:
        if (
            _trie_cache["trie"] is not None
            and _trie_cache["db_url"] == cur_url
            and now < _trie_cache["expires_at"]
        ):
            return _trie_cache["trie"]

    with db.conn() as c:
        rows = c.execute(
            """
            SELECT id, simplified, traditional
            FROM glossary_entries
            WHERE status = 'approved'
            ORDER BY id ASC
            """
        ).fetchall()

    trie: dict[str, Any] = {}
    for r in rows:
        simp = r["simplified"]
        if simp:
            _insert_term(trie, simp, r["id"])
        trad = r.get("traditional")
        if trad and trad != simp:
            _insert_term(trie, trad, r["id"])

    with _trie_lock:
        _trie_cache["trie"] = trie
        _trie_cache["expires_at"] = time.monotonic() + _TRIE_TTL_S
        _trie_cache["db_url"] = cur_url
    return trie


def _is_ascii_alnum(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


def find_in_text(text: str, max_len: int = 8) -> list[tuple[int, int, str]]:
    """Leftmost-longest non-overlapping scan of approved glossary forms in text (code-point offsets)."""
    if not text or max_len <= 0:
        return []
    trie = _get_trie()
    if not trie:
        return []

    n = len(text)
    matches: list[tuple[int, int, str]] = []
    i = 0
    while i < n:
        node: dict[str, Any] | None = trie
        best: tuple[int, int, str] | None = None
        limit_j = min(n, i + max_len)
        for j in range(i, limit_j):
            node = node.get(text[j])
            if node is None:
                break
            entry_id = node.get(_END)
            if entry_id is not None:
                # Guard ASCII-alphanumeric terms like "996" against matching inside "1996".
                left_blocked = _is_ascii_alnum(text[i]) and i > 0 and _is_ascii_alnum(text[i - 1])
                right_blocked = _is_ascii_alnum(text[j]) and j + 1 < n and _is_ascii_alnum(text[j + 1])
                if not left_blocked and not right_blocked:
                    best = (i, j + 1, entry_id)
        if best is not None:
            matches.append(best)
            i = best[1]
        else:
            i += 1
    return matches
